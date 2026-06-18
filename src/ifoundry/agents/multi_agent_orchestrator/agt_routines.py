"""AGT routines for multi-agent orchestrator workflow.

This module implements AGT routines for orchestration governance:
- Resolve orchestrator policy path from environment-driven policy base folder
- Evaluate agent routing and collaboration decisions against policy conditions
- Format governance notes for orchestrator decision transparency
- Validate inter-agent communication and handoff decisions
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path

from agentmesh.governance.multi_agent_policy import (
    ActionRecord,
    AggregateFunction,
    CollectiveCondition,
    MultiAgentAction,
    MultiAgentPolicy,
    MultiAgentPolicyEvaluator,
)

from ifoundry.config import get_policy_path
from ifoundry.governance.manager import ActionDecision, GovernanceManager

logger = logging.getLogger(__name__)

DEFAULT_ORCHESTRATOR_POLICY_FILE = "multi_agent_orchestrator.yaml"
_orchestrator_governance_manager: GovernanceManager | None = None
_control_tower_evaluator: MultiAgentPolicyEvaluator | None = None


@dataclass
class OrchestratorGovernanceResult:
    """Result of orchestrator governance policy evaluation."""

    approved: bool
    decision_type: str  # 'route_to_faq', 'route_to_writer', 'collaborate', etc.
    reason: str | None = None
    approvers: list[str] | None = None


def _get_orchestrator_policy_path() -> Path:
    """Resolve orchestrator policy path using environment policy base folder.

    Resolution order:
    1. ``GOVERNANCE_POLICY_BASE_DIR`` (if set) + orchestrator policy file
    2. Parent folder of ``GOVERNANCE_POLICY_PATH`` + orchestrator policy file

    Policy filename defaults to ``multi_agent_orchestrator.yaml`` and can be
    overridden with ``ORCHESTRATOR_GOVERNANCE_POLICY_FILE``.
    """
    policy_file = os.getenv(
        "ORCHESTRATOR_GOVERNANCE_POLICY_FILE", DEFAULT_ORCHESTRATOR_POLICY_FILE
    ).strip()

    base_dir_value = os.getenv("GOVERNANCE_POLICY_BASE_DIR")
    if base_dir_value and base_dir_value.strip():
        policy_base_dir = Path(base_dir_value.strip())
    else:
        policy_base_dir = get_policy_path().parent

    return policy_base_dir / policy_file


def initialize_governance_runtime() -> None:
    """Initialize request-level and collective governance runtime.

    This method initializes two distinct governance layers:
    1) Request-level policy checks from YAML via GovernanceManager.
    2) CONTROL TOWER collective policies via MultiAgentPolicyEvaluator.
    """
    global _orchestrator_governance_manager, _control_tower_evaluator

    policy_path = _get_orchestrator_policy_path()
    _orchestrator_governance_manager = GovernanceManager(policy_path=policy_path)
    logger.info("Orchestrator AGT governance initialized with policy: %s", policy_path)

    # ====================================================================
    # CONTROL TOWER (Collective Governance Layer)
    # This mirrors AGT collective-policy examples:
    # - Fleet-level constraints across recent action windows
    # - Separate from request-level route/collaborate checks
    # ====================================================================
    _control_tower_evaluator = MultiAgentPolicyEvaluator()

    # Cap collaborative (multi-agent) orchestration bursts across the mesh.
    _control_tower_evaluator.add_policy(
        MultiAgentPolicy(
            name="control-tower-collaborative-rate-limit",
            condition=CollectiveCondition(
                aggregate=AggregateFunction.COUNT,
                filter_tool="multi_agent_collaboration",
                window_seconds=60.0,
                threshold=10.0,
            ),
            action=MultiAgentAction.DENY,
        )
    )

    # Track route volume with a non-blocking alert policy for observability.
    _control_tower_evaluator.add_policy(
        MultiAgentPolicy(
            name="control-tower-route-volume-alert",
            condition=CollectiveCondition(
                aggregate=AggregateFunction.COUNT,
                filter_action="route_agents",
                window_seconds=60.0,
                threshold=30.0,
            ),
            action=MultiAgentAction.ALERT,
        )
    )
    logger.info("Control Tower collective evaluator initialized with 2 policies")


def check_routing_governance(
    user_request: str, detected_intent: str, target_agents: list[str]
) -> OrchestratorGovernanceResult:
    """Evaluate orchestrator routing decision against governance policy.

    Args:
        user_request: User's input text.
        detected_intent: Detected intent ('question', 'content_generation', 'collaborative').
        target_agents: List of agents proposed for routing (e.g., ['faq_reader', 'writer_reviewer']).

    Returns:
        OrchestratorGovernanceResult with approval status and routing metadata.
    """
    global _orchestrator_governance_manager
    if _orchestrator_governance_manager is None:
        initialize_governance_runtime()

    assert _orchestrator_governance_manager is not None

    decision = _orchestrator_governance_manager.evaluate_action(
        action="route_agents",
        params={
            "request_length": len(user_request),
            "detected_intent": detected_intent,
            "target_agent_count": len(target_agents),
            "target_agents": ",".join(target_agents),
        },
        agent_id="multi-agent-orchestrator",
    )

    return OrchestratorGovernanceResult(
        approved=decision.decision == ActionDecision.ALLOW,
        decision_type=f"route_to_{target_agents[0] if target_agents else 'unknown'}",
        reason=decision.reason,
        approvers=decision.approvers,
    )


def check_collaboration_governance(
    request: str, faq_context: str | None, draft_content: str | None
) -> OrchestratorGovernanceResult:
    """Evaluate inter-agent collaboration decision against governance policy.

    Args:
        request: Original user request.
        faq_context: FAQ answer context (if FAQ agent was consulted).
        draft_content: Draft content from writer agent (if writer-reviewer was consulted).

    Returns:
        OrchestratorGovernanceResult with approval status and collaboration metadata.
    """
    global _orchestrator_governance_manager
    if _orchestrator_governance_manager is None:
        initialize_governance_runtime()

    assert _orchestrator_governance_manager is not None

    decision = _orchestrator_governance_manager.evaluate_action(
        action="collaborate_agents",
        params={
            "has_faq_context": bool(faq_context),
            "faq_context_length": len(faq_context) if faq_context else 0,
            "has_draft_content": bool(draft_content),
            "draft_content_length": len(draft_content) if draft_content else 0,
            "request_length": len(request),
        },
        agent_id="multi-agent-orchestrator",
    )

    return OrchestratorGovernanceResult(
        approved=decision.decision == ActionDecision.ALLOW,
        decision_type="collaborate",
        reason=decision.reason,
        approvers=decision.approvers,
    )


def check_control_tower_collective(
    user_request: str,
    detected_intent: str,
    target_agents: list[str],
) -> OrchestratorGovernanceResult:
    """Evaluate fleet-level collective constraints (CONTROL TOWER).

    This is intentionally separate from request-level governance checks.
    It enforces cross-request, cross-agent constraints within a rolling window.
    """
    global _control_tower_evaluator
    if _control_tower_evaluator is None:
        initialize_governance_runtime()

    assert _control_tower_evaluator is not None

    collaboration_tool = (
        "multi_agent_collaboration" if len(target_agents) > 1 else "single_agent_route"
    )

    # Evaluate the collective policy before recording this action.
    verdict = _control_tower_evaluator.evaluate(
        agent_id="orchestrator-control-tower",
        action="route_agents",
        tool_name=collaboration_tool,
        params={
            "request_length": len(user_request),
            "detected_intent": detected_intent,
            "target_agent_count": len(target_agents),
        },
    )

    approved = bool(getattr(verdict, "allowed", True))
    violated = getattr(verdict, "violated_policies", []) or []

    if approved:
        _control_tower_evaluator.record_action(
            ActionRecord(
                agent_id="orchestrator-control-tower",
                action="route_agents",
                tool_name=collaboration_tool,
            )
        )
        return OrchestratorGovernanceResult(
            approved=True,
            decision_type="control_tower_collective",
        )

    reason = "Control Tower collective policy denied this orchestration action"
    if violated:
        reason = f"{reason}: {', '.join(violated)}"

    return OrchestratorGovernanceResult(
        approved=False,
        decision_type="control_tower_collective",
        reason=reason,
        approvers=None,
    )


def get_control_tower_window_stats(window_seconds: float = 60.0) -> dict[str, int]:
    """Return current CONTROL TOWER aggregate statistics for diagnostics."""
    global _control_tower_evaluator
    if _control_tower_evaluator is None:
        initialize_governance_runtime()

    assert _control_tower_evaluator is not None
    return _control_tower_evaluator.get_window_stats(window_seconds=window_seconds)


def format_governance_note(result: OrchestratorGovernanceResult) -> str:
    """Format orchestrator governance decision into user-readable note.

    Args:
        result: Governance result from routing or collaboration evaluation.

    Returns:
        Formatted governance status string for output display.
    """
    if result.approved:
        return f"\n[Governance: OK] Routing: {result.decision_type}"

    note = f"\n[Governance: DENIED] Routing: {result.decision_type}"
    if result.reason:
        note += f"\nReason: {result.reason}"
    if result.approvers:
        note += f"\nRequired approvers: {', '.join(result.approvers)}"
    return note
