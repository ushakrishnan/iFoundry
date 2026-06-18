"""Governance manager built on Agent Governance Toolkit.

This module provides a simple policy decision API for workflows:
allow, deny, or require approval.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any

from agent_framework import Agent
from agentmesh.governance import GovernanceDenied, govern

from ifoundry.config import get_policy_path

logger = logging.getLogger(__name__)


class ActionDecision(Enum):
    """Governance decision outcomes for a requested action."""

    ALLOW = "allow"
    DENY = "deny"
    REQUIRE_APPROVAL = "require_approval"


@dataclass
class GovernanceDecision:
    """Structured result for one policy evaluation."""

    decision: ActionDecision
    reason: str | None = None
    approvers: list[str] | None = None
    rule_name: str | None = None


class GovernanceManager:
    """Evaluate workflow actions against a governance policy."""

    def __init__(self, policy_path: str | Path | None = None) -> None:
        """Create a governance manager instance.

        Args:
            policy_path: Optional policy path override. If omitted,
                ``GOVERNANCE_POLICY_PATH`` from environment is used.
        """
        resolved_path = Path(policy_path) if policy_path is not None else get_policy_path()
        self.policy_path = resolved_path

        try:
            self.safe_action = govern(
                self._execute_action,
                policy=str(self.policy_path),
                agent_id="writer-reviewer-workflow",
            )
            logger.info("Governance initialized with policy: %s", self.policy_path)
        except Exception as exc:
            logger.error("Failed to initialize governance wrapper: %s", exc)
            self.safe_action = None

    @staticmethod
    def _execute_action(**kwargs: Any) -> dict[str, Any]:
        """No-op callable wrapped by AGT policy evaluation.

        Args:
            **kwargs: Action context arguments passed to governance.

        Returns:
            A minimal success payload when governance allows execution.
        """
        return {"approved": True, "context": kwargs}

    def evaluate_action(
        self,
        action: str,
        params: dict[str, Any],
        agent_id: str = "writer-reviewer-workflow",
    ) -> GovernanceDecision:
        """Evaluate whether a given action is permitted by policy.

        Args:
            action: Action type identifier, for example ``send_email``.
            params: Context fields used by policy conditions.
            agent_id: Logical agent id used for audit attribution.

        Returns:
            A normalized ``GovernanceDecision``.
        """
        if not self.safe_action:
            return GovernanceDecision(
                decision=ActionDecision.DENY,
                reason="Governance wrapper not available",
            )

        try:
            action_context = {"type": action, **params}
            self.safe_action(action=action_context, agent_id=agent_id)
            return GovernanceDecision(
                decision=ActionDecision.ALLOW,
                reason="Policy check passed",
            )
        except GovernanceDenied as exc:
            policy_decision = getattr(exc, "decision", None)
            decision_action = getattr(policy_decision, "action", "deny")
            matched_rule = getattr(policy_decision, "matched_rule", None)
            reason = getattr(policy_decision, "reason", str(exc))
            approvers = getattr(policy_decision, "approvers", None)

            auto_rejected_approval = (
                isinstance(reason, str)
                and "approval rejected by system:auto-reject" in reason.lower()
                and isinstance(matched_rule, str)
                and matched_rule.startswith("require-approval")
            )

            decision = (
                ActionDecision.REQUIRE_APPROVAL
                if decision_action == "require_approval" or auto_rejected_approval
                else ActionDecision.DENY
            )

            return GovernanceDecision(
                decision=decision,
                reason=reason,
                approvers=approvers,
                rule_name=matched_rule,
            )
        except Exception as exc:
            logger.error("Error evaluating action '%s': %s", action, exc)
            return GovernanceDecision(
                decision=ActionDecision.DENY,
                reason=f"Policy evaluation error: {exc}",
            )

    def can_execute(self, action: str, params: dict[str, Any]) -> bool:
        """Return whether policy allows immediate execution.

        Args:
            action: Action type identifier.
            params: Context fields for policy evaluation.

        Returns:
            ``True`` when decision is ``ALLOW``, otherwise ``False``.
        """
        return self.evaluate_action(action, params).decision == ActionDecision.ALLOW

    def requires_approval(self, action: str, params: dict[str, Any]) -> tuple[bool, list[str]]:
        """Return whether policy requires approval and suggested approvers.

        Args:
            action: Action type identifier.
            params: Context fields for policy evaluation.

        Returns:
            Tuple of ``(requires_approval, approver_list)``.
        """
        decision = self.evaluate_action(action, params)
        requires = decision.decision == ActionDecision.REQUIRE_APPROVAL
        approvers = decision.approvers or ["security-team", "compliance-team"]
        return requires, approvers

    def wrap_agent(self, agent: Agent, enforce: bool = False) -> Agent:
        """Attach governance metadata to an agent instance.

        Args:
            agent: Agent object to annotate.
            enforce: Whether caller intends hard enforcement mode.

        Returns:
            The same agent instance with governance metadata attached.
        """
        agent._governance_manager = self
        agent._governance_enforce = enforce
        return agent


_governance_manager: GovernanceManager | None = None


def get_governance_manager(policy_path: str | Path | None = None) -> GovernanceManager:
    """Return a singleton governance manager for the process.

    Args:
        policy_path: Optional policy path override during first creation.

    Returns:
        Shared ``GovernanceManager`` instance.
    """
    global _governance_manager
    if _governance_manager is None:
        _governance_manager = GovernanceManager(policy_path)
    return _governance_manager


def initialize_governance(policy_path: str | Path | None = None) -> None:
    """Initialize governance singleton eagerly.

    Args:
        policy_path: Optional policy path override during initialization.
    """
    get_governance_manager(policy_path)
