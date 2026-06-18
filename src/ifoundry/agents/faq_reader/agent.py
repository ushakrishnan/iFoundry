"""FAQ reader agent: complete agent implementation with local file retrieval.

This module provides the full FAQ agent:
- Agent definitions (faq_reader, finalizer)
- Document retrieval and ranking  
- Deterministic fallback answering
- CLI interface with clean I/O

Agent routines in this file are focused on:
- Foundry/Azure model client construction
- Agent Framework agent and workflow orchestration
- Reliability fallback when model output is weak

Note: unlike the writer-reviewer example, this FAQ example currently does not
apply hard-blocking policy enforcement before returning output.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import re
import sys
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path

from azure.identity import DefaultAzureCredential
from dotenv import load_dotenv

from agent_framework import Agent, AgentExecutor, WorkflowBuilder
from agent_framework.openai import OpenAIChatClient

# Allow direct script execution without requiring package installation.
if __package__ is None or __package__ == "":
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from ifoundry.config import get_auth_mode, get_faq_dir, get_model_name, require_env
from ifoundry.agents.common import log_step, log_substep
# ============================================================================
# AGT ROUTINES: Import AGT-specific governance functions from agt_routines.py
# These functions handle FAQ policy evaluation, policy-path resolution using
# environment policy base folder settings, and governance status formatting.
# ============================================================================
from ifoundry.agents.faq_reader.agt_routines import (
    check_faq_governance,
    format_governance_note,
    initialize_governance_runtime,
)

logger = logging.getLogger(__name__)

EXIT_SUCCESS = 0
EXIT_FAILURE = 1
EXIT_ERROR = 2


@dataclass
class FaqDocument:
    """Represents one FAQ source file and its contents."""

    path: Path
    title: str
    content: str


def build_chat_client() -> OpenAIChatClient:
    """Create OpenAI-compatible chat client from environment settings.

    Returns:
        Configured chat client.

    Raises:
        ValueError: If required environment variables are missing or invalid.
    """
    endpoint = require_env("FOUNDRY_PROJECT_ENDPOINT")
    model_name = get_model_name()
    auth_mode = get_auth_mode()

    if auth_mode == "aad":
        return OpenAIChatClient(
            azure_endpoint=endpoint,
            credential=DefaultAzureCredential(),
            model=model_name,
        )

    if auth_mode == "key":
        api_key = require_env("FOUNDRY_API_KEY")
        return OpenAIChatClient(
            azure_endpoint=endpoint,
            api_key=api_key,
            model=model_name,
        )

    raise ValueError("FOUNDRY_AUTH_MODE must be either 'aad' or 'key'.")


def build_faq_agent(client: OpenAIChatClient) -> Agent:
    """Create FAQ agent that answers strictly from provided file snippets."""
    return Agent(
        client,
        name="faq_reader",
        instructions=(
            "You are an FAQ assistant. Answer using ONLY the provided FAQ context. "
            "If the answer is not present in the context, say that the FAQ files do not "
            "contain enough information. Keep responses concise and factual."
        ),
    )


def build_faq_finalizer_agent(client: OpenAIChatClient) -> Agent:
    """Create finalizer agent that returns only the polished final FAQ answer."""
    return Agent(
        client,
        name="faq_finalizer",
        instructions=(
            "Return only the final user-facing answer in plain text. "
            "Do not repeat instructions, prompts, or chain metadata. "
            "End with a short 'Sources:' line listing file names used."
        ),
    )


async def run_faq_workflow(
    question: str,
    context_block: str,
    client: OpenAIChatClient,
) -> str:
    """Run FAQ reader workflow and return model-produced answer text."""
    faq_reader_executor = AgentExecutor(build_faq_agent(client), id="faq_reader")
    faq_finalize_executor = AgentExecutor(build_faq_finalizer_agent(client), id="faq_finalize")
    workflow = (
        WorkflowBuilder(
            start_executor=faq_reader_executor,
            name="faq_reader_flow",
            description="Answer questions from local FAQ files.",
            output_executors=[faq_finalize_executor],
        )
        .add_chain([faq_reader_executor, faq_finalize_executor])
        .build()
    )

    prompt = (
        "You are answering a user FAQ question using local knowledge files.\n\n"
        "FAQ context from local files:\n"
        f"{context_block}\n\n"
        "User question:\n"
        f"{question}\n\n"
        "Task:\n"
        "1) Answer using only the FAQ context.\n"
        "2) If context is insufficient, state that clearly.\n"
        "3) Include 'Sources:' with file names used."
    )

    result = await workflow.run(prompt)
    outputs = [str(item).strip() for item in result.get_outputs()]
    return outputs[-1] if outputs else ""


def create_parser() -> argparse.ArgumentParser:
    """Create argument parser for FAQ agent CLI.

    Returns:
        Configured argument parser.
    """
    parser = argparse.ArgumentParser(
        description="FAQ file-answering agent with local knowledge retrieval.",
    )
    parser.add_argument(
        "question",
        nargs="?",
        default="How do I run the writer-reviewer agent?",
        help="Question for the FAQ agent.",
    )
    parser.add_argument(
        "--faq-dir",
        default=str(get_faq_dir()),
        help="Directory containing markdown FAQ files.",
    )
    parser.add_argument(
        "--top-k",
        type=int,
        default=2,
        help="Number of relevant FAQ files to include in context.",
    )
    return parser


def read_faq_documents(faq_dir: Path) -> list[FaqDocument]:
    """Load FAQ markdown files from disk.

    Args:
        faq_dir: Directory containing FAQ markdown files.

    Returns:
        List of FAQ document objects.

    Raises:
        ValueError: If FAQ directory does not exist or has no FAQ files.
    """
    if not faq_dir.exists() or not faq_dir.is_dir():
        raise ValueError(f"FAQ directory not found: {faq_dir}")

    docs: list[FaqDocument] = []
    for file_path in sorted(faq_dir.glob("*.md")):
        content = file_path.read_text(encoding="utf-8")
        first_line = content.splitlines()[0] if content.splitlines() else file_path.stem
        title = first_line.lstrip("# ").strip() or file_path.stem
        docs.append(FaqDocument(path=file_path, title=title, content=content))

    if not docs:
        raise ValueError(f"No markdown FAQ files found in: {faq_dir}")

    return docs


def tokenize(text: str) -> set[str]:
    """Tokenize text into lowercase word set for simple retrieval scoring.

    Args:
        text: Input text.

    Returns:
        Unique lowercase token set.
    """
    return set(re.findall(r"[a-zA-Z0-9_]+", text.lower()))


def select_relevant_docs(question: str, docs: list[FaqDocument], top_k: int) -> list[FaqDocument]:
    """Select top FAQ documents by token overlap with the question.

    Args:
        question: User question string.
        docs: Candidate FAQ documents.
        top_k: Number of documents to return.

    Returns:
        Ranked list of relevant documents.
    """
    question_tokens = tokenize(question)

    scored: list[tuple[int, FaqDocument]] = []
    for doc in docs:
        overlap = len(question_tokens & tokenize(doc.content))
        scored.append((overlap, doc))

    scored.sort(key=lambda item: item[0], reverse=True)
    picked = [doc for score, doc in scored if score > 0][: max(1, top_k)]

    if picked:
        return picked

    return docs[: max(1, top_k)]


def build_context_block(docs: list[FaqDocument]) -> str:
    """Build prompt context from selected FAQ documents.

    Args:
        docs: Selected FAQ documents.

    Returns:
        Combined context text containing source labels and content.
    """
    sections: list[str] = []
    for doc in docs:
        sections.append(f"[SOURCE: {doc.path.name}]\n{doc.content.strip()}")
    return "\n\n".join(sections)


def normalize_text(text: str) -> str:
    """Normalize text for rough semantic matching.

    Args:
        text: Arbitrary input text.

    Returns:
        Lowercased alphanumeric-only text with normalized spacing.
    """
    return " ".join(re.findall(r"[a-zA-Z0-9_]+", text.lower()))


def extract_question_answer_pairs(content: str) -> list[tuple[str, str]]:
    """Extract markdown FAQ question-answer pairs from one document.

    Args:
        content: Markdown document content.

    Returns:
        List of (question, answer) tuples.
    """
    pairs: list[tuple[str, str]] = []
    question: str | None = None
    answer_lines: list[str] = []

    for line in content.splitlines():
        stripped = line.strip()
        if stripped.startswith("## "):
            if question and answer_lines:
                pairs.append((question, "\n".join(answer_lines).strip()))
            question = stripped[3:].strip()
            answer_lines = []
            continue

        if question and stripped:
            answer_lines.append(stripped)

    if question and answer_lines:
        pairs.append((question, "\n".join(answer_lines).strip()))

    return pairs


def find_faq_fallback_answer(question: str, docs: list[FaqDocument]) -> tuple[str, str] | None:
    """Find best deterministic answer from FAQ files by heading similarity.

    Args:
        question: User question.
        docs: Candidate FAQ documents.

    Returns:
        Tuple of (answer, source_file) or ``None`` when no confident match is found.
    """
    normalized_question = normalize_text(question)
    best_score = 0.0
    best_answer: tuple[str, str] | None = None

    for doc in docs:
        for faq_question, faq_answer in extract_question_answer_pairs(doc.content):
            score = SequenceMatcher(None, normalized_question, normalize_text(faq_question)).ratio()
            if score > best_score:
                best_score = score
                best_answer = (faq_answer, doc.path.name)

    if best_answer and best_score >= 0.45:
        return best_answer

    return None


def format_fallback_answer(answer: str, source_file: str) -> str:
    """Format deterministic fallback answer consistently.

    Args:
        answer: Answer text extracted from FAQ files.
        source_file: Source file name used for the answer.

    Returns:
        Final formatted answer string.
    """
    return f"{answer}\n\nSources: {source_file}"


def is_weak_model_answer(answer: str) -> bool:
    """Detect weak model answers that should trigger deterministic fallback.

    Args:
        answer: Model-produced answer text.

    Returns:
        ``True`` when answer appears low-quality or malformed.
    """
    stripped = answer.strip()
    if not stripped:
        return True

    if stripped.endswith("?"):
        return True

    if len(stripped.split()) < 4:
        return True

    return False


async def answer_question(question: str, faq_dir: Path, top_k: int, client: OpenAIChatClient) -> str:
    """Generate an FAQ-grounded answer using Foundry-hosted model.

    Workflow steps:
    1. Load FAQ documents and select relevant ones by similarity
    2. Build context block from selected documents
    3. Run FAQ workflow with language model
    4. Apply quality guardrail (fallback if answer is weak)
    5. Evaluate against governance policy and format final output

    Args:
        question: User question.
        faq_dir: Directory containing FAQ files.
        top_k: Number of selected FAQ files for context.
        client: Chat client for agent execution.

    Returns:
        Agent response string.
    """
    # ========================================================================
    # STEP 1: Load FAQ Documents and Select Relevant Ones
    # Read FAQ files and find most relevant documents by token similarity
    # ========================================================================
    log_step(logger, 1, "Loading and selecting relevant FAQ documents")
    docs = read_faq_documents(faq_dir)
    selected_docs = select_relevant_docs(question, docs, top_k)
    log_substep(logger, f"Loaded {len(docs)} FAQ documents from {faq_dir}")
    log_substep(logger, f"Selected top {len(selected_docs)} documents for context")

    # ========================================================================
    # STEP 2: Build Context Block from Selected Documents
    # Combine selected FAQ sources into a single context prompt
    # ========================================================================
    log_step(logger, 2, "Building context block from selected documents")
    context_block = build_context_block(selected_docs)

    # ========================================================================
    # STEP 3: Run FAQ Workflow with Language Model
    # Execute the FAQ answer generation with LLM
    # ========================================================================
    log_step(logger, 3, "Running FAQ generation workflow")

    # Agent routine: run the FAQ workflow.
    model_answer = await run_faq_workflow(question, context_block, client)

    final_answer: str
    source_count: int

    # ========================================================================
    # STEP 4: Apply Quality Guardrail (Deterministic Fallback if Weak)
    # Check if model answer is weak, fallback to FAQ matching if needed
    # ========================================================================
    log_step(logger, 4, "Applying quality guardrail")

    # Agent routine: reliability guardrail for weak model output.
    if not is_weak_model_answer(model_answer):
        log_substep(logger, "Model answer quality acceptable")
        final_answer = model_answer
        source_count = len(selected_docs)
    else:
        log_substep(logger, "Model answer quality weak, applying fallback")
        # Agent routine: deterministic fallback keeps answers grounded.
        fallback = find_faq_fallback_answer(question, docs)
        if fallback:
            log_substep(logger, "Found deterministic FAQ match")
            answer_text, source_file = fallback
            final_answer = format_fallback_answer(answer_text, source_file)
            source_count = 1
        else:
            final_answer = "The FAQ files do not contain enough information to answer this question.\n\nSources: none"
            source_count = 0

    # ========================================================================
    # STEP 5: Evaluate Against Governance Policy and Format Output
    # Check final answer against FAQ policy and append governance note
    # ========================================================================
    log_step(logger, 5, "Evaluating against governance policy")

    # ========================================================================
    governance_result = check_faq_governance(question, final_answer, source_count)
    governance_note = format_governance_note(governance_result)
    logger.info("FAQ workflow complete")
    return final_answer + governance_note


def configure_runtime() -> None:
    """Load environment and configure logging for CLI execution."""
    load_dotenv()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    )
    # AGT ROUTINES: Initialize FAQ governance runtime
    # Loads FAQ policy from the env-based policy base folder and prepares
    # the policy engine for evaluation during answer generation.
    initialize_governance_runtime()



def main() -> int:
    """Run FAQ agent CLI entrypoint.

    Returns:
        Process exit code.
    """
    configure_runtime()
    parser = create_parser()
    args = parser.parse_args()

    faq_dir = Path(args.faq_dir)

    try:
        # AGT ROUTINES: Execute workflow that includes FAQ policy evaluation
        # The answer flow runs retrieval + generation and then applies AGT
        # policy checks before producing the final output text.
        # Agent routine: build model client and run workflow end-to-end.
        client = build_chat_client()
        answer = asyncio.run(answer_question(args.question, faq_dir, args.top_k, client))
    except KeyboardInterrupt:
        print("Interrupted by user", file=sys.stderr)
        return 130
    except ValueError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return EXIT_FAILURE

    print(answer)
    return EXIT_SUCCESS


if __name__ == "__main__":
    sys.exit(main())
