"""AGT (Automated Governance Toolkit) routines for writer-reviewer workflow.

This module implements AGT routines only:
- Governance checks and policy evaluation
- Trust scoring integration
- Approval workflow management

General agent orchestration (agent building, workflow execution) is in agent.py.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from ifoundry.governance.manager import ActionDecision, get_governance_manager, initialize_governance

logger = logging.getLogger(__name__)


@dataclass
class GovernanceResult:
    """Result of governance policy evaluation."""

    approved: bool
    reason: str | None = None
    approvers: list[str] | None = None


def initialize_governance_runtime() -> None:
    """Initialize AGT governance system from policy configuration.

    Loads governance policies and sets up trust scoring infrastructure.
    Called once at agent startup.
    """
    initialize_governance()
    logger.info("AGT governance initialized from GOVERNANCE_POLICY_PATH or default path")


def check_content_governance(content: str, context: str = "email") -> GovernanceResult:
    """Evaluate generated content against AGT governance policy.

    Args:
        content: Generated content to evaluate.
        context: Content context (email, announcement, etc).

    Returns:
        GovernanceResult with approval status and metadata.
    """
    governance = get_governance_manager()
    action_type = "send_email" if context == "email" else "content_publish"

    decision = governance.evaluate_action(
        action=action_type,
        params={
            "content_type": context,
            "content_length": len(content),
        },
    )

    if decision.decision == ActionDecision.ALLOW:
        return GovernanceResult(approved=True)

    if decision.decision == ActionDecision.REQUIRE_APPROVAL:
        return GovernanceResult(
            approved=False,
            reason=decision.reason or "Governance approval required",
            approvers=decision.approvers or [],
        )

    return GovernanceResult(
        approved=False,
        reason=decision.reason or "Content blocked by governance policy",
        approvers=None,
    )


def format_governance_note(result: GovernanceResult) -> str:
    """Format governance status as output note.

    Args:
        result: Governance evaluation result.

    Returns:
        Formatted governance note for output.
    """
    if result.approved:
        return "[GOVERNANCE: Policy approved]"

    note = "\n\n[GOVERNANCE: Approval Required]\n"
    if result.reason:
        note += f"Reason: {result.reason}\n"
    if result.approvers:
        note += f"Approvers: {', '.join(result.approvers)}\n"
    note += "This content requires review before delivery.\n"
    return note
