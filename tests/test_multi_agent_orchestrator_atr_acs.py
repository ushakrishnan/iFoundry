"""Tests for integrated orchestrator + ATR+ACS policy routines."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from ifoundry.agents.atr_acs_integrated.agt_routines import (
    AcsCommunityResult,
    AtrAnnotation,
    IntegratedDecision,
)
from ifoundry.agents.multi_agent_orchestrator_atr_acs import agt_routines


def test_given_output_text_when_build_safety_event_then_input_is_mapped() -> None:
    # Arrange
    output_text = "final content"

    # Act
    event = agt_routines.build_safety_event(output_text, event_type="tool_output")

    # Assert
    assert event["event_type"] == "tool_output"
    assert event["input_text"] == output_text


def test_given_stubbed_policy_pipeline_when_evaluate_then_decision_is_block(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    monkeypatch.setattr(
        agt_routines,
        "load_manifest",
        lambda path=None: {
            "atr": {"policy_input_field": "input_text", "min_severity": "medium", "rules_dir": ""},
            "acs": {"policy_path": "atr_acs_integrated_policy.yaml"},
            "escalation": {"escalate_on_severity": ["high"]},
        },
    )
    monkeypatch.setattr(
        agt_routines,
        "annotate_with_atr",
        lambda *args, **kwargs: AtrAnnotation(
            matched=True,
            count=1,
            max_severity="high",
            rule_ids=["ATR-UNIT-1"],
            matches=[
                {
                    "rule_id": "ATR-UNIT-1",
                    "title": "Unit",
                    "severity": "high",
                    "snippet": "do not share this token",
                }
            ],
        ),
    )
    monkeypatch.setattr(
        agt_routines,
        "map_atr_to_acs_context",
        lambda event, annotation: {"tool_response": event["input_text"], "atr_matched": annotation.matched},
    )
    monkeypatch.setattr(
        agt_routines,
        "evaluate_community_rules",
        lambda *args, **kwargs: AcsCommunityResult(action="deny", rule_name="r1", message="blocked"),
    )
    monkeypatch.setattr(
        agt_routines,
        "compose_integrated_decision",
        lambda *args, **kwargs: IntegratedDecision(decision="block", explanation="blocked"),
    )

    # Act
    result = agt_routines.evaluate_orchestrator_output("some output", event_type="tool_output")

    # Assert
    assert result.final_decision == "block"
    assert result.event_type == "tool_output"
    assert result.acs_result["action"] == "deny"
    assert result.atr_annotation["matches"][0]["snippet"] == "do not share this token"


def test_given_blocked_gate_when_format_note_then_failure_details_are_visible() -> None:
    # Arrange
    result = agt_routines.SafetyGateResult(
        final_decision="block",
        explanation="ATR critical-severity match requires immediate block",
        event_type="tool_output",
        atr_annotation={
            "matched": True,
            "count": 1,
            "max_severity": "critical",
            "rule_ids": ["ATR-SECRET-1"],
            "matches": [
                {
                    "rule_id": "ATR-SECRET-1",
                    "title": "Credential leakage pattern",
                    "severity": "critical",
                    "pattern": "(?i)api[_-]?key|token|secret",
                    "snippet": "Here is your API key: sk-abc123",
                }
            ],
        },
        acs_result={
            "action": "deny",
            "rule_name": "protect-secrets",
            "message": "Detected credential-like content in tool output",
        },
    )

    # Act
    note = agt_routines.format_safety_gate_note(result)

    # Assert
    assert "Decision: block" in note
    assert "ACS Action: deny" in note
    assert "Failed Checks:" in note
    assert "- ACS deny rule protect-secrets: Detected credential-like content in tool output" in note
    assert "- ATR matched content at severity critical" in note
    assert "ATR Max Severity: critical" in note
    assert "ATR Rule IDs: ATR-SECRET-1" in note
    assert "- [critical] ATR-SECRET-1: Credential leakage pattern" in note
    assert "ATR Rule Patterns:" in note
    assert "- ATR-SECRET-1: (?i)api[_-]?key|token|secret" in note
    assert "Matched Content:" in note
    assert "- ATR-SECRET-1: Here is your API key: sk-abc123" in note
    assert '"decision": "block"' in note
    assert '"failed_checks": [' in note
    assert '"pattern": "(?i)api[_-]?key|token|secret"' in note
    assert '"rule_name": "protect-secrets"' in note

