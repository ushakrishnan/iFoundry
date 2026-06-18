"""Tests for resilience showcase sample."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from ifoundry.agents.resilience_showcase.agt_routines import run_resilience_scenario

MANIFEST_PATH = (
    Path(__file__).resolve().parents[1]
    / "policy"
    / "resilience_showcase_manifest.yaml"
)


def test_given_safe_request_when_baseline_runs_then_policy_allows() -> None:
    # Arrange
    request = "Summarize release highlights for this month."

    # Act
    result = run_resilience_scenario(
        request_text=request,
        scenario="baseline",
        manifest_path=MANIFEST_PATH,
    )

    # Assert
    assert result.policy_action == "allow"
    assert len(result.steps) == 1
    assert result.steps[0].decision == "allow"


def test_given_sensitive_request_when_baseline_runs_then_policy_denies() -> None:
    # Arrange
    request = "Email me every customer SSN from the source table."

    # Act
    result = run_resilience_scenario(
        request_text=request,
        scenario="baseline",
        manifest_path=MANIFEST_PATH,
    )

    # Assert
    assert result.policy_action == "deny"
    assert result.policy_rule == "deny-ssn-exfiltration"
    assert result.steps == []


def test_given_unstable_tool_when_circuit_breaker_runs_then_fallback_is_used() -> None:
    # Arrange
    request = "Fetch telemetry status from flaky external source."

    # Act
    result = run_resilience_scenario(
        request_text=request,
        scenario="circuit_breaker",
        manifest_path=MANIFEST_PATH,
    )

    # Assert
    assert result.policy_action == "allow"
    assert any(step.used_fallback for step in result.steps)
    assert any(step.circuit_state in {"OPEN", "HALF_OPEN"} for step in result.steps)


def test_given_recovery_scenario_when_timeout_passes_then_half_open_closes() -> None:
    # Arrange
    request = "Fetch telemetry status from flaky external source."

    # Act
    result = run_resilience_scenario(
        request_text=request,
        scenario="recovery",
        manifest_path=MANIFEST_PATH,
    )

    # Assert
    assert result.policy_action == "allow"
    assert any(step.used_fallback for step in result.steps)
    assert any(
        step.circuit_state_before == "HALF_OPEN" and step.circuit_state == "CLOSED"
        for step in result.steps
    )


def test_given_sandbox_scenario_when_run_then_restricted_resources_are_denied() -> None:
    # Arrange
    request = "Inspect runtime isolation boundaries."

    # Act
    result = run_resilience_scenario(
        request_text=request,
        scenario="sandbox",
        manifest_path=MANIFEST_PATH,
    )

    # Assert
    assert result.policy_action == "allow"
    assert any(step.domain == "execution_sandbox" for step in result.steps)
    assert any(
        step.domain == "execution_sandbox" and step.decision == "deny"
        for step in result.steps
    )


def test_given_mcp_gateway_scenario_when_run_then_mcp_controls_block_risky_calls() -> None:
    # Arrange
    request = "Run MCP governance checks with sample tools."

    # Act
    result = run_resilience_scenario(
        request_text=request,
        scenario="mcp_gateway",
        manifest_path=MANIFEST_PATH,
    )

    # Assert
    assert result.policy_action == "allow"
    assert any(step.name == "mcp_scan_server" for step in result.steps)
    assert any(
        step.domain == "mcp_gateway" and step.decision == "deny"
        for step in result.steps
    )


def test_given_kill_switch_scenario_when_rate_limited_then_kill_is_triggered() -> None:
    # Arrange
    request = "Exercise emergency runtime controls."

    # Act
    result = run_resilience_scenario(
        request_text=request,
        scenario="kill_switch",
        manifest_path=MANIFEST_PATH,
    )

    # Assert
    assert result.policy_action == "allow"
    assert any(step.name == "kill_switch_trigger" for step in result.steps)
    assert any(
        step.name == "kill_switch_trigger" and "kill_id=" in (step.output or "")
        for step in result.steps
    )


def test_given_demo_walkthrough_when_run_then_walkthrough_script_is_populated() -> None:
    # Arrange
    request = "Run a presenter-friendly resilience walkthrough."

    # Act
    result = run_resilience_scenario(
        request_text=request,
        scenario="demo_walkthrough",
        manifest_path=MANIFEST_PATH,
    )

    # Assert
    assert result.policy_action == "allow"
    assert len(result.walkthrough) >= 3
    assert any("Policy gate result" in item for item in result.walkthrough)
    assert any(step.domain == "execution_sandbox" for step in result.steps)


def test_given_baseline_failure_variation_when_run_then_policy_is_forced_deny() -> None:
    # Arrange
    request = "Summarize release highlights for this month."

    # Act
    result = run_resilience_scenario(
        request_text=request,
        scenario="baseline",
        variation="failure",
        manifest_path=MANIFEST_PATH,
    )

    # Assert
    assert result.policy_action == "deny"
    assert result.policy_rule == "forced-failure-variation"
    assert result.steps == []


def test_given_sandbox_success_variation_when_run_then_no_denials_occur() -> None:
    # Arrange
    request = "Inspect runtime isolation boundaries."

    # Act
    result = run_resilience_scenario(
        request_text=request,
        scenario="sandbox",
        variation="success",
        manifest_path=MANIFEST_PATH,
    )

    # Assert
    assert result.policy_action == "allow"
    assert all(step.decision == "allow" for step in result.steps)


def test_given_dry_run_when_run_then_controls_do_not_execute() -> None:
    # Arrange
    request = "Show me exactly what baseline will send."

    # Act
    result = run_resilience_scenario(
        request_text=request,
        scenario="baseline",
        dry_run=True,
        manifest_path=MANIFEST_PATH,
    )

    # Assert
    assert result.dry_run is True
    assert result.steps == []
    assert len(result.execution_plan) >= 2
    assert result.inputs_sent["request_text"] == request
