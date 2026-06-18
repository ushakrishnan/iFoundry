"""Multi-agent orchestrator: agent mesh implementation for coordinated workflows.

This module provides the multi-agent orchestration interface:
- Agent definitions (FAQ reader, writer, reviewer)
- Workflow orchestration (routing between FAQ reader and writer-reviewer)
- Inter-agent collaboration patterns
- CLI argument parsing and main entry point

All AGT-specific governance and policy logic is delegated to agt_routines.py.

Agent Mesh Pattern:
- Orchestrator detects user intent and routes to specialized agents
- FAQ Reader agent handles factual questions
- Writer-Reviewer agent handles content generation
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
# AGT ROUTINES: Import AGT-specific orchestration functions from agt_routines.py
# These functions handle orchestrator policy evaluation, routing decisions,
# collaboration governance, and decision transparency formatting.
# ============================================================================
from ifoundry.agents.multi_agent_orchestrator.agt_routines import (
    check_collaboration_governance,
    check_control_tower_collective,
    check_routing_governance,
    format_governance_note,
    get_control_tower_window_stats,
    initialize_governance_runtime,
)

logger = logging.getLogger(__name__)

EXIT_SUCCESS = 0
EXIT_FAILURE = 1
EXIT_ERROR = 2


# ============================================================================
# ORCHESTRATOR DATA MODELS
# These models capture orchestrator state at each decision point:
# - IntentDetection: User request classification and routing decision
# - AgentCallResult: Output from individual agent execution
# - OrchestratorResult: Final output with governance metadata
# ============================================================================


@dataclass
class IntentDetection:
    """Result of orchestrator intent analysis."""

    intent: str  # 'question', 'content_generation', 'collaborative'
    confidence: float  # 0.0 to 1.0
    target_agents: list[str]  # ['faq_reader'], ['writer_reviewer'], or both
    rationale: str


@dataclass
class AgentCallResult:
    """Output from a single specialized agent execution."""

    agent_name: str
    success: bool
    output: str
    error: str | None = None


@dataclass
class OrchestratorResult:
    """Container for orchestrator output and governance status."""

    routing_decision: IntentDetection
    agent_results: list[AgentCallResult]
    final_output: str
    # AGT ROUTINES: Governance decision metadata
    governance_approved: bool
    governance_reason: str | None = None
    governance_approvers: list[str] | None = None
    control_tower_approved: bool = True
    control_tower_reason: str | None = None


def create_parser() -> argparse.ArgumentParser:
    """Build command-line parser for orchestrator execution.

    Returns:
        Configured argument parser.
    """
    parser = argparse.ArgumentParser(
        description="Multi-agent orchestrator coordinating FAQ reader and writer-reviewer.",
    )
    parser.add_argument(
        "request",
        nargs="?",
        default=(
            "Write a product launch email for a new analytics dashboard, "
            "but first research what features we highlight."
        ),
        help="User request for orchestrator routing and execution.",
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


def build_faq_agent(client: OpenAIChatClient) -> Agent:
    """Create FAQ agent for answering factual questions.

    Args:
        client: Chat client used by the agent.

    Returns:
        Configured FAQ agent.
    """
    return Agent(
        client,
        name="faq_reader",
        instructions=(
            "You are a knowledgeable FAQ assistant. Answer the user's question "
            "based on your knowledge. Provide clear, concise answers. "
            "If you don't know something, say so explicitly."
        ),
    )


def build_writer_agent(client: OpenAIChatClient) -> Agent:
    """Create writer agent for content generation.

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
            "Create a strong initial draft. If context or feedback is provided, "
            "incorporate it into your content naturally."
        ),
    )


def build_reviewer_agent(client: OpenAIChatClient) -> Agent:
    """Create reviewer agent for quality feedback on drafts.

    Args:
        client: Chat client used by the agent.

    Returns:
        Configured reviewer agent.
    """
    return Agent(
        client,
        name="reviewer",
        instructions=(
            "You are a strict editor. Review draft content and provide concise, "
            "actionable feedback as 3-5 bullet points focused on clarity, structure, "
            "and tone."
        ),
    )


def detect_intent_from_request(request: str) -> IntentDetection:
    """Analyze request text to detect user intent for routing.
    
    Classifies requests into three categories:
    - 'question': Factual questions (how, what, why, explain, list, etc.)
    - 'content_generation': Content creation (write, create, draft, compose, etc.)
    - 'collaborative': Both research and content (combination of above)

    Args:
        request: User's natural-language request text.

    Returns:
        IntentDetection with routing decision.
    """
    request_lower = request.lower()
    
    # Keywords for factual questions
    question_keywords = {
        "how", "what", "where", "when", "why", "which", "who", 
        "explain", "describe", "list", "summarize", "tell me",
        "are", "is", "can", "do", "does", "did", "get", "show"
    }
    
    # Keywords for content generation
    creation_keywords = {
        "write", "create", "draft", "compose", "generate", "design",
        "produce", "build", "develop", "make", "prepare", "author",
        "announce", "email", "letter", "report", "document"
    }
    
    # Check for research + creation (collaborative)
    has_research = any(
        word in request_lower for word in 
        ["research", "find", "look", "search", "explore", "investigate", "first"]
    )
    has_creation = any(word in request_lower for word in creation_keywords)
    has_question = any(word in request_lower for word in question_keywords)
    
    if has_research and has_creation:
        return IntentDetection(
            intent="collaborative",
            confidence=0.85,
            target_agents=["faq_reader", "writer_reviewer"],
            rationale="Request requires both research and content creation",
        )
    elif has_creation:
        return IntentDetection(
            intent="content_generation",
            confidence=0.80,
            target_agents=["writer_reviewer"],
            rationale="Request focuses on creating or composing content",
        )
    elif has_question or len(request) < 100:
        return IntentDetection(
            intent="question",
            confidence=0.75,
            target_agents=["faq_reader"],
            rationale="Request appears to be a factual question",
        )
    else:
        return IntentDetection(
            intent="collaborative",
            confidence=0.60,
            target_agents=["faq_reader", "writer_reviewer"],
            rationale="Default to collaborative when intent is ambiguous",
        )


async def call_faq_agent(question: str, client: OpenAIChatClient) -> AgentCallResult:
    """Execute FAQ agent for question answering.

    Args:
        question: User question to answer.
        client: Chat client for agent execution.

    Returns:
        AgentCallResult with FAQ agent output.
    """
    try:
        faq_executor = AgentExecutor(build_faq_agent(client), id="faq_reader")
        
        # Create a 2-executor workflow (required by WorkflowBuilder)
        faq_confirmer = AgentExecutor(
            Agent(
                client,
                name="response_finalizer",
                instructions="You are a response finalizer. Output the answer provided.",
            ),
            id="response_finalizer",
        )
        
        workflow = (
            WorkflowBuilder(
                start_executor=faq_executor,
                name="faq_query_flow",
                description="FAQ reader answers question",
                output_executors=[faq_confirmer],
            )
            .add_chain([faq_executor, faq_confirmer])
            .build()
        )
        
        result = await workflow.run(question)
        outputs = [str(item).strip() for item in result.get_outputs()]
        output = outputs[-1] if outputs else ""
        
        return AgentCallResult(
            agent_name="faq_reader", success=True, output=output, error=None
        )
    except Exception as exc:
        logger.error("FAQ agent execution failed: %s", exc)
        return AgentCallResult(
            agent_name="faq_reader", success=False, output="", error=str(exc)
        )


async def call_writer_reviewer_agents(
    request: str, faq_context: str | None, client: OpenAIChatClient
) -> AgentCallResult:
    """Execute writer-reviewer workflow for content generation.

    Args:
        request: Content generation request.
        faq_context: Optional FAQ context to incorporate into writing.
        client: Chat client for agent execution.

    Returns:
        AgentCallResult with writer-reviewer output.
    """
    try:
        writer_draft_executor = AgentExecutor(build_writer_agent(client), id="writer_draft")
        reviewer_executor = AgentExecutor(build_reviewer_agent(client), id="reviewer_feedback")
        writer_refine_executor = AgentExecutor(build_writer_agent(client), id="writer_refine")

        workflow = (
            WorkflowBuilder(
                start_executor=writer_draft_executor,
                name="writer_reviewer_flow",
                description="Writer drafts, reviewer gives feedback, writer refines.",
                output_executors=[reviewer_executor, writer_refine_executor],
            )
            .add_chain([writer_draft_executor, reviewer_executor, writer_refine_executor])
            .build()
        )

        # If FAQ context is available, incorporate it into the prompt
        context_note = ""
        if faq_context:
            context_note = f"\nContext from FAQ research:\n{faq_context}\n\n"

        prompt = (
            f"{context_note}"
            "User request:\n"
            f"{request}\n\n"
            "Workflow requirements:\n"
            "1) Writer drafts content in plain text.\n"
            "2) Reviewer provides actionable feedback.\n"
            "3) Writer refines based on feedback and returns only the final content."
        )

        result = await workflow.run(prompt)
        outputs = [str(item).strip() for item in result.get_outputs()]
        refined_content = outputs[-1] if outputs else ""

        return AgentCallResult(
            agent_name="writer_reviewer", success=True, output=refined_content, error=None
        )
    except Exception as exc:
        logger.error("Writer-reviewer execution failed: %s", exc)
        return AgentCallResult(
            agent_name="writer_reviewer", success=False, output="", error=str(exc)
        )


async def orchestrate(user_request: str, client: OpenAIChatClient) -> OrchestratorResult:
    """Execute orchestrator workflow: detect intent and route to agents.

        Workflow steps:
        1. Detect intent from request
        2. Validate routing via governance
        3. Validate collective fleet constraints via CONTROL TOWER
        4. Execute target agent(s)
        5. Validate collaboration via governance
        6. Aggregate and return results

        Args:
            user_request: User's natural-language request.
            client: Chat client for agent execution.

        Returns:
            OrchestratorResult with routing decision, agent outputs, and governance metadata.
    """
    logger.info("Starting orchestrator workflow")

    # ========================================================================
    # STEP 1: Detect Intent from Request
    # Analyze request to determine routing target(s)
    # ========================================================================
    intent_detection = detect_intent_from_request(user_request)

    log_step(logger, 1, "Detecting intent from request")
    log_substep(
        logger,
        "Intent detected: %s (confidence: %.2f) -> routing to: %s"
        % (
        intent_detection.intent,
        intent_detection.confidence,
        ", ".join(intent_detection.target_agents),
        ),
    )

    # ========================================================================
    # STEP 2: Validate Routing via Governance
    # Check if routing decision is permitted by policy
    # ========================================================================
    routing_governance = check_routing_governance(
        user_request,
        intent_detection.intent,
        intent_detection.target_agents,
    )

    log_step(logger, 2, "Validating routing via governance")
    if not routing_governance.approved:
        logger.warning(
            "Routing decision denied by governance: %s", routing_governance.reason
        )
        return OrchestratorResult(
            routing_decision=intent_detection,
            agent_results=[],
            final_output="Routing decision blocked by governance policy.",
            governance_approved=False,
            governance_reason=routing_governance.reason,
            governance_approvers=routing_governance.approvers,
            control_tower_approved=True,
            control_tower_reason=None,
        )

    # ========================================================================
    # STEP 3: Validate CONTROL TOWER Collective Constraints
    # Fleet-level rolling-window governance across orchestration activity
    # ========================================================================
    log_step(logger, 3, "Validating Control Tower collective constraints")
    control_tower_result = check_control_tower_collective(
        user_request,
        intent_detection.intent,
        intent_detection.target_agents,
    )
    stats = get_control_tower_window_stats(window_seconds=60.0)
    log_substep(
        logger,
        "Control Tower 60s window: actions=%d, unique_agents=%d"
        % (stats.get("total_actions", 0), stats.get("unique_agents", 0)),
    )
    if not control_tower_result.approved:
        logger.warning("Control Tower denied orchestration: %s", control_tower_result.reason)
        return OrchestratorResult(
            routing_decision=intent_detection,
            agent_results=[],
            final_output="Routing blocked by Control Tower collective policy.",
            governance_approved=False,
            governance_reason=control_tower_result.reason,
            governance_approvers=None,
            control_tower_approved=False,
            control_tower_reason=control_tower_result.reason,
        )

    # ========================================================================
    # STEP 4: Execute Target Agent(s)
    # Run FAQ and/or Writer-Reviewer as determined by routing
    # ========================================================================
    log_step(logger, 4, "Executing target agents")
    agent_results: list[AgentCallResult] = []
    faq_output: str | None = None

    # Execute FAQ agent if in routing
    if "faq_reader" in intent_detection.target_agents:
        log_substep(logger, "Executing FAQ reader agent")
        faq_result = await call_faq_agent(user_request, client)
        agent_results.append(faq_result)
        if faq_result.success:
            faq_output = faq_result.output

    # Execute writer-reviewer agents if in routing
    if "writer_reviewer" in intent_detection.target_agents:
        log_substep(logger, "Executing writer-reviewer workflow")
        writer_result = await call_writer_reviewer_agents(user_request, faq_output, client)
        agent_results.append(writer_result)

    # ========================================================================
    # STEP 5: Validate Collaboration via Governance
    # When both agents were used, check collaboration is permitted
    # ========================================================================
    log_step(logger, 5, "Validating collaboration via governance")
    draft_output = next(
        (r.output for r in agent_results if r.agent_name == "writer_reviewer"),
        None,
    )

    if "faq_reader" in intent_detection.target_agents and (
        "writer_reviewer" in intent_detection.target_agents
    ):
        collaboration_governance = check_collaboration_governance(
            user_request, faq_output, draft_output
        )
        if not collaboration_governance.approved:
            logger.warning(
                "Collaboration decision denied by governance: %s",
                collaboration_governance.reason,
            )
            return OrchestratorResult(
                routing_decision=intent_detection,
                agent_results=agent_results,
                final_output="Collaboration blocked by governance policy.",
                governance_approved=False,
                governance_reason=collaboration_governance.reason,
                governance_approvers=collaboration_governance.approvers,
                control_tower_approved=True,
                control_tower_reason=None,
            )

    # ========================================================================
    # STEP 6: Aggregate and Return Results
    # Compose final output from all executed agents
    # ========================================================================
    log_step(logger, 6, "Aggregating and returning results")
    output_parts = []

    for result in agent_results:
        if result.success:
            output_parts.append(f"[{result.agent_name.upper()}]\n{result.output}")
        else:
            output_parts.append(
                f"[{result.agent_name.upper()}] Error: {result.error}"
            )

    final_output = "\n\n".join(output_parts)
    logger.info("Orchestrator workflow complete")

    return OrchestratorResult(
        routing_decision=intent_detection,
        agent_results=agent_results,
        final_output=final_output,
        governance_approved=True,
        governance_reason=None,
        governance_approvers=None,
        control_tower_approved=True,
        control_tower_reason=None,
    )


def format_final_output(result: OrchestratorResult) -> str:
    """Render final output text including orchestrator decision transparency.

    Args:
        result: Orchestrator result with routing and governance metadata.

    Returns:
        Final plain-text output for CLI display.
    """
    output = result.final_output

    # Append orchestrator decision transparency
    output += f"\n\n[ORCHESTRATOR DECISION]\n"
    output += f"Intent: {result.routing_decision.intent}\n"
    output += f"Confidence: {result.routing_decision.confidence:.2%}\n"
    output += f"Rationale: {result.routing_decision.rationale}\n"
    output += f"Routed to: {', '.join(result.routing_decision.target_agents)}\n"

    # ========================================================================
    # AGT ROUTINES: Governance Status Appended to Output
    # Formats the governance decision into a user-readable note
    # ========================================================================
    governance_note = format_governance_note(
        check_routing_governance(
            "",
            result.routing_decision.intent,
            result.routing_decision.target_agents,
        )
    )
    output += governance_note

    # ========================================================================
    # CONTROL TOWER STATUS (Collective Governance Layer)
    # Explicitly separated from request-level governance note above.
    # ========================================================================
    if result.control_tower_approved:
        output += "\n[Control Tower: OK] Collective fleet constraints passed"
    else:
        output += "\n[Control Tower: DENIED] Collective fleet constraints blocked this request"
        if result.control_tower_reason:
            output += f"\nControl Tower reason: {result.control_tower_reason}"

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
    # Loads the orchestration policy from disk and prepares the policy engine
    initialize_governance_runtime()


def main() -> int:
    """Run multi-agent orchestrator CLI entrypoint.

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
        # AGT ROUTINES: Orchestrate multi-agent workflow with governance evaluation
        # Runs the full orchestration loop including routing and agent execution
        result = asyncio.run(orchestrate(args.request, client))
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
    # Handle Unicode encoding for Windows PowerShell
    try:
        print(output)
    except UnicodeEncodeError:
        # Fallback: replace Unicode characters with ASCII equivalents
        output_safe = output.replace("✓", "[OK]").replace("✗", "[DENIED]")
        print(output_safe)
    return EXIT_SUCCESS


if __name__ == "__main__":
    sys.exit(main())
