"""AGT routines for FAQ reader workflow.

This module implements AGT routines only:
- Resolve FAQ policy path from environment-driven policy base folder
- Evaluate FAQ answers against policy conditions
- Format governance notes for final output
"""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass
from pathlib import Path

from ifoundry.config import get_policy_path
from ifoundry.governance.manager import ActionDecision, GovernanceManager

logger = logging.getLogger(__name__)

DEFAULT_FAQ_POLICY_FILE = "faq_reader.yaml"
_faq_governance_manager: GovernanceManager | None = None


@dataclass
class GovernanceResult:
    """Result of FAQ governance policy evaluation."""

    approved: bool
    reason: str | None = None
    approvers: list[str] | None = None


def _get_faq_policy_path() -> Path:
    """Resolve FAQ policy path using environment policy base folder.

    Resolution order:
    1. ``GOVERNANCE_POLICY_BASE_DIR`` (if set) + FAQ policy file
    2. Parent folder of ``GOVERNANCE_POLICY_PATH`` + FAQ policy file

    Policy filename defaults to ``faq_reader.yaml`` and can be overridden with
    ``FAQ_GOVERNANCE_POLICY_FILE``.
    """
    policy_file = os.getenv("FAQ_GOVERNANCE_POLICY_FILE", DEFAULT_FAQ_POLICY_FILE).strip()

    base_dir_value = os.getenv("GOVERNANCE_POLICY_BASE_DIR")
    if base_dir_value and base_dir_value.strip():
        policy_base_dir = Path(base_dir_value.strip())
    else:
        policy_base_dir = get_policy_path().parent

    return policy_base_dir / policy_file


def initialize_governance_runtime() -> None:
    """Initialize FAQ governance manager from FAQ-specific policy file."""
    global _faq_governance_manager

    policy_path = _get_faq_policy_path()
    _faq_governance_manager = GovernanceManager(policy_path=policy_path)
    logger.info("FAQ AGT governance initialized with policy: %s", policy_path)


def _has_sensitive_terms(text: str) -> bool:
    """Detect whether text appears to request sensitive credential material."""
    sensitive_patterns = [
        r"\bapi[\s_-]?key\b",
        r"\bpassword\b",
        r"\bsecret\b",
        r"\btoken\b",
        r"\bconnection\s+string\b",
        r"\bprivate\s+key\b",
        r"\bclient\s+secret\b",
    ]
    return any(re.search(pattern, text, flags=re.IGNORECASE) for pattern in sensitive_patterns)


def check_faq_governance(question: str, answer: str, source_count: int) -> GovernanceResult:
    """Evaluate FAQ output against FAQ governance policy.

    Args:
        question: User question.
        answer: Final answer text selected by the FAQ workflow.
        source_count: Number of sources attached to the answer.

    Returns:
        GovernanceResult with approval status and metadata.
    """
    global _faq_governance_manager
    if _faq_governance_manager is None:
        initialize_governance_runtime()

    assert _faq_governance_manager is not None
    sensitive_prompt = _has_sensitive_terms(question)

    decision = _faq_governance_manager.evaluate_action(
        action="faq_answer",
        params={
            "question_length": len(question),
            "answer_length": len(answer),
            "source_count": source_count,
            "contains_sensitive_terms": sensitive_prompt,
        },
        agent_id="faq-reader-workflow",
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
        reason=decision.reason or "FAQ response blocked by governance policy",
        approvers=None,
    )


def format_governance_note(result: GovernanceResult) -> str:
    """Format FAQ governance status for final output."""
    if result.approved:
        return "\n\n[GOVERNANCE: FAQ policy approved]"

    note = "\n\n[GOVERNANCE: FAQ approval required]\n"
    if result.reason:
        note += f"Reason: {result.reason}\n"
    if result.approvers:
        note += f"Approvers: {', '.join(result.approvers)}\n"
    note += "This response requires review before reuse.\n"
    return note
