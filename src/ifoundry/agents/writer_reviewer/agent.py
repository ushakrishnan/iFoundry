"""Writer-reviewer agent: command-line interface and agent definitions.

This module provides the agent interface:
- Agent definitions (writer, reviewer)
- Workflow orchestration (building and executing the collaboration workflow)
- CLI argument parsing and main entry point

All AGT-specific governance and policy logic is delegated to agt_routines.py.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from dataclasses import dataclass
from pathlib import Path

from azure.identity import DefaultAzureCredential
from dotenv import load_dotenv

from agent_framework import Agent, AgentExecutor, WorkflowBuilder
from agent_framework.openai import OpenAIChatClient

# Allow direct script execution without requiring package installation.
if __package__ is None or __package__ == "":
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from ifoundry.config import get_auth_mode, get_model_name, require_env
from ifoundry.agents.common import log_step, log_substep
# ============================================================================
# AGT ROUTINES: Import all AGT-specific functions from agt_routines.py
# These functions handle governance policy evaluation, approval workflows, and
# trust scoring decisions on the refined content before final output.
# ============================================================================
from ifoundry.agents.writer_reviewer.agt_routines import (
    check_content_governance,
    format_governance_note,
    initialize_governance_runtime,
)

logger = logging.getLogger(__name__)

EXIT_SUCCESS = 0
EXIT_FAILURE = 1
EXIT_ERROR = 2

# ============================================================================
# AGT ROUTINES: CollaborationResult dataclass extension
# Stores governance metadata returned from AGT policy evaluation:
# - governance_approved: Whether content passed all policy gates
# - governance_reason: Explanation if approval was denied
# - governance_approvers: List of approvers needed for REQUIRE_APPROVAL actions
# ============================================================================

@dataclass
class CollaborationResult:
    """Container for workflow output and governance status."""

    reviewer_feedback: str
    refined_content: str
    governance_approved: bool
    # AGT ROUTINES: Governance decision metadata from policy evaluation
    governance_reason: str | None = None
    governance_approvers: list[str] | None = None


def create_parser() -> argparse.ArgumentParser:
    """Build command-line parser for writer-reviewer execution.

    Returns:
        Configured argument parser.
    """
    parser = argparse.ArgumentParser(
        description="Writer-Reviewer collaboration agent with policy enforcement.",
    )
    parser.add_argument(
        "request",
        nargs="?",
        default="Write a short launch announcement for a productivity app update.",
        help="User content request for the writer agent.",
    )
    parser.add_argument(
        "--server",
        action="store_true",
        help="Enable server mode placeholder used by agentdev debugging tasks.",
    )
    return parser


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


def build_writer_agent(client: OpenAIChatClient) -> Agent:
    """Create writer agent for drafting and refinement.

    Args:
        client: Chat client used by the agent.

    Returns:
        Configured writer agent.
    """
    return Agent(
        client,
        name="writer",
        instructions=(
            "You are a clear, concise writer. Produce plain-text content only. "
            "First create a strong initial draft, then if reviewer feedback is provided, "
            "revise the content to address each feedback point."
        ),
    )


def build_reviewer_agent(client: OpenAIChatClient) -> Agent:
    """Create reviewer agent for quality feedback.

    Args:
        client: Chat client used by the agent.

    Returns:
        Configured reviewer agent.
    """
    return Agent(
        client,
        name="reviewer",
        instructions=(
            "You are a strict editor. Review draft content and provide concise, actionable "
            "feedback as 3-5 bullet points focused on clarity, structure, and tone."
        ),
    )


async def run_collaboration(
    user_request: str, client: OpenAIChatClient
) -> CollaborationResult:
    """Execute writer-reviewer workflow with AGT governance gate.
    Workflow steps:
    1. Build workflow with writer-draft, reviewer-feedback, writer-refine executors
    2. Execute workflow to generate drafts, feedback, and refined content
    3. Evaluate refined content against governance policy
    4. Return collaboration result with governance metadata

    Args:
        user_request: Natural-language user prompt for content generation.
        client: Chat client for agent execution.

    Returns:
        Collaboration result with governance metadata.
    """
    logger.info("Starting writer-reviewer collaboration workflow")
    # ========================================================================
    # STEP 1: Build Workflow with Writer-Reviewer Executors
    # Create pipeline: writer-draft -> reviewer-feedback -> writer-refine
    # ========================================================================
    log_step(logger, 1, "Building workflow executors")

    writer_draft_executor = AgentExecutor(build_writer_agent(client), id="writer_draft")
    reviewer_executor = AgentExecutor(build_reviewer_agent(client), id="reviewer_feedback")
    writer_refine_executor = AgentExecutor(build_writer_agent(client), id="writer_refine")

    workflow = (
        WorkflowBuilder(
            start_executor=writer_draft_executor,
            name="writer_reviewer_flow",
            description="Writer creates draft, reviewer gives feedback, writer refines.",
            output_executors=[reviewer_executor, writer_refine_executor],
        )
        .add_chain([writer_draft_executor, reviewer_executor, writer_refine_executor])
        .build()
    )

    # ========================================================================
    # STEP 2: Execute Workflow
    # Run the full writer -> reviewer -> refiner pipeline
    # ========================================================================
    log_step(logger, 2, "Executing workflow pipeline")

    prompt = (
        "User request:\n"
        f"{user_request}\n\n"
        "Workflow requirements:\n"
        "1) Writer drafts content in plain text.\n"
        "2) Reviewer provides concise actionable feedback.\n"
        "3) Writer refines content based on that feedback and returns only refined content."
    )
    result = await workflow.run(prompt)
    outputs = [str(item).strip() for item in result.get_outputs()]

    reviewer_feedback = outputs[0] if outputs else ""
    refined_content = outputs[-1] if outputs else ""
    log_substep(logger, "Writer drafted content")
    log_substep(logger, "Reviewer provided feedback")
    log_substep(logger, "Writer refined content")
    # ========================================================================
    # STEP 3: Evaluate Against Governance Policy
    # Check refined content against governance rules
    # ========================================================================
    log_step(logger, 3, "Evaluating content against governance policy")

    # ========================================================================
    # AGT ROUTINES: Governance Policy Gate
    # Evaluates the refined content against the governance policy rules
    # from src/ifoundry/governance/policy/basic.yaml
    # Policy outcomes:
    #   - ALLOW: Content approved, no further action needed
    #   - REQUIRE_APPROVAL: Content needs manual approval (auto-rejected if no handler)
    #   - DENY: Content blocked by policy
    # ========================================================================
    governance_result = check_content_governance(refined_content, context="email")

    return CollaborationResult(
        reviewer_feedback=reviewer_feedback,
        refined_content=refined_content,
        governance_approved=governance_result.approved,
        governance_reason=governance_result.reason,
        governance_approvers=governance_result.approvers,
    )


def format_final_output(result: CollaborationResult) -> str:
    """Render final output text including AGT governance status note.

    Args:
        result: Collaboration result with governance metadata.

    Returns:
        Final plain-text output for CLI display.
    """
    output = result.refined_content
    # ========================================================================
    # AGT ROUTINES: Governance Status Appended to Output
    # Formats the governance decision into a user-readable note that shows:
    # - Whether content was approved or requires review
    # - Reason for denial (if applicable)
    # - List of required approvers (if applicable)
    # ========================================================================
    governance_note = format_governance_note(
        check_content_governance(result.refined_content, context="email")
    )
    # AGT ROUTINES: Append governance status to final CLI output
    output += governance_note
    return output


def run_server_mode_notice() -> None:
    """Emit stable server-mode message used by debugging tasks."""
    print("Server mode is enabled for local debugging via agentdev.")


def configure_runtime() -> None:
    """Load environment and configure logging for CLI execution."""
    load_dotenv()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    )
    # AGT ROUTINES: Initialize governance at runtime
    # Loads the governance policy from disk and prepares the policy engine
    # for evaluation calls throughout the agent's lifecycle
    initialize_governance_runtime()


def main() -> int:
    """Run writer-reviewer agent CLI entrypoint.

    Returns:
        Process exit code.
    """
    configure_runtime()
    parser = create_parser()
    args = parser.parse_args()

    if args.server:
        run_server_mode_notice()

    try:
        client = build_chat_client()
        # AGT ROUTINES: Orchestrate workflow with governance evaluation
        # Runs the full writer-reviewer collaboration loop and captures governance decisions
        result = asyncio.run(run_collaboration(args.request, client))
    except KeyboardInterrupt:
        print("Interrupted by user", file=sys.stderr)
        return 130
    except ValueError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return EXIT_FAILURE

    output = format_final_output(result)
    print(output)
    return EXIT_SUCCESS


if __name__ == "__main__":
    sys.exit(main())
