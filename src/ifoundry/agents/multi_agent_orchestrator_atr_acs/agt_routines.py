"""AGT routines for integrated orchestrator + ATR + ACS safety gating.

This module isolates policy/evaluation responsibilities from agent orchestration:
- Build safety-evaluation event payload from orchestrator output
- Execute ATR annotation + ACS policy checks
- Compose and format final safety-gate status notes
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from ifoundry.agents.atr_acs_integrated.agt_routines import (
    annotate_with_atr,
    compose_integrated_decision,
    evaluate_community_rules,
    load_manifest,
    map_atr_to_acs_context,
)

_DEFAULT_MANIFEST = (
    Path(__file__).resolve().parents[4]
    / "policy"
    / "atr_acs_integrated_manifest.yaml"
)


@dataclass
class SafetyGateResult:
    """Safety gate evaluation result for orchestrator output."""

    final_decision: str
    explanation: str
    event_type: str
    atr_annotation: dict[str, object]
    acs_result: dict[str, object]


# ============================================================================
# AGT ROUTINES: Build policy event payload from orchestrator output text.
# This keeps event-shaping logic centralized and reusable.
# ============================================================================
def build_safety_event(output_text: str, *, event_type: str = "tool_output") -> dict[str, object]:
    """Create policy-evaluation event from orchestrator output text."""
    return {
        "event_type": event_type,
        "input_text": output_text,
    }


# ============================================================================
# AGT ROUTINES: Evaluate orchestrator output with ATR annotation + ACS policy.
# This executes the full policy pipeline and returns normalized gate status.
# ============================================================================
def evaluate_orchestrator_output(
    output_text: str,
    *,
    event_type: str = "tool_output",
    manifest_path: Path | None = None,
) -> SafetyGateResult:
    """Run ATR+ACS policy gate over orchestrator output text."""
    manifest = load_manifest(manifest_path or _DEFAULT_MANIFEST)

    atr_cfg = manifest.get("atr", {})
    acs_cfg = manifest.get("acs", {})
    escalation_cfg = manifest.get("escalation", {})

    if not isinstance(atr_cfg, dict) or not isinstance(acs_cfg, dict) or not isinstance(escalation_cfg, dict):
        raise ValueError("Manifest sections atr/acs/escalation must be mappings")

    event = build_safety_event(output_text, event_type=event_type)

    # AGT CALL: run ATR annotation over orchestrator output payload.
    annotation = annotate_with_atr(
        str(event.get(str(atr_cfg.get("policy_input_field", "input_text")), "")),
        min_severity=str(atr_cfg.get("min_severity", "medium")),
        rules_dir=(str(atr_cfg.get("rules_dir", "")).strip() or None),
    )

    # AGT CALL: map ATR metadata + payload into ACS evaluation context.
    acs_context = map_atr_to_acs_context(event, annotation)

    policy_path_value = str(acs_cfg.get("policy_path", "")).strip()
    policy_path = ((manifest_path or _DEFAULT_MANIFEST).parent / policy_path_value).resolve()

    # AGT CALL: run ACS policy evaluation against mapped context.
    acs_result = evaluate_community_rules(acs_context, policy_path=policy_path)

    decision = compose_integrated_decision(
        annotation,
        acs_result,
        escalate_on_severity=[str(value) for value in escalation_cfg.get("escalate_on_severity", ["high"])],
    )

    return SafetyGateResult(
        final_decision=decision.decision,
        explanation=decision.explanation,
        event_type=event_type,
        atr_annotation={
            "matched": annotation.matched,
            "count": annotation.count,
            "max_severity": annotation.max_severity,
            "rule_ids": annotation.rule_ids,
            "matches": annotation.matches,
        },
        acs_result={
            "action": acs_result.action,
            "rule_name": acs_result.rule_name,
            "message": acs_result.message,
        },
    )


# ============================================================================
# AGT ROUTINES: Format policy-gate summary for CLI/orchestrator output.
# ============================================================================
def _format_atr_match_lines(matches: list[dict[str, object]]) -> list[str]:
    """Render ATR matches into compact, human-readable detail lines."""
    lines: list[str] = []
    for match in matches[:3]:
        rule_id = str(match.get("rule_id", "unknown"))
        severity = str(match.get("severity", "unknown"))
        title = str(match.get("title", "Untitled rule"))
        lines.append(f"- [{severity}] {rule_id}: {title}")
    return lines


def _format_atr_pattern_lines(matches: list[dict[str, object]]) -> list[str]:
    """Render underlying ATR rule patterns when they are available locally."""
    lines: list[str] = []
    for match in matches[:3]:
        pattern = match.get("pattern")
        if not isinstance(pattern, str) or not pattern.strip():
            continue

        rule_id = str(match.get("rule_id", "unknown"))
        lines.append(f"- {rule_id}: {pattern.strip()}")
    return lines


def _format_atr_snippet_lines(matches: list[dict[str, object]]) -> list[str]:
    """Render exact offending text snippets when ATR exposes them."""
    lines: list[str] = []
    for match in matches[:3]:
        snippet = match.get("snippet")
        if not isinstance(snippet, str) or not snippet.strip():
            continue

        rule_id = str(match.get("rule_id", "unknown"))
        cleaned_snippet = " ".join(snippet.strip().split())
        lines.append(f"- {rule_id}: {cleaned_snippet}")
    return lines


def _build_failed_checks(result: SafetyGateResult) -> list[str]:
    """Summarize the concrete checks that caused a block or escalation."""
    failed_checks: list[str] = []
    atr_annotation = result.atr_annotation
    acs_result = result.acs_result

    if str(acs_result.get("action", "")).lower() == "deny":
        rule_name = acs_result.get("rule_name") or "unnamed-rule"
        message = acs_result.get("message") or "Community policy denied the output"
        failed_checks.append(f"ACS deny rule {rule_name}: {message}")

    if atr_annotation.get("matched"):
        max_severity = str(atr_annotation.get("max_severity", "unknown"))
        if result.final_decision == "block":
            failed_checks.append(f"ATR matched content at severity {max_severity}")
        elif result.final_decision == "escalate":
            failed_checks.append(f"ATR matched content requiring manual review at severity {max_severity}")

    return failed_checks


def _build_details_payload(result: SafetyGateResult) -> dict[str, object]:
    """Create machine-readable safety-gate details for troubleshooting."""
    return {
        "decision": result.final_decision,
        "event_type": result.event_type,
        "reason": result.explanation,
        "failed_checks": _build_failed_checks(result),
        "atr": result.atr_annotation,
        "acs": result.acs_result,
    }


# ============================================================================
# AGT ROUTINES: Format policy-gate summary for CLI/orchestrator output.
# ============================================================================
def format_safety_gate_note(result: SafetyGateResult) -> str:
    """Render ATR+ACS safety gate status as plain-text note."""
    atr_annotation = result.atr_annotation
    acs_result = result.acs_result
    failed_checks = _build_failed_checks(result)

    lines = [
        "",
        "[ATR+ACS SAFETY GATE]",
        f"Decision: {result.final_decision}",
        f"Event Type: {result.event_type}",
        f"Reason: {result.explanation}",
        f"ACS Action: {acs_result.get('action', 'unknown')}",
    ]

    rule_name = acs_result.get("rule_name")
    if rule_name:
        lines.append(f"ACS Rule: {rule_name}")

    acs_message = acs_result.get("message")
    if acs_message and acs_message != result.explanation:
        lines.append(f"ACS Message: {acs_message}")

    if failed_checks:
        lines.append("Failed Checks:")
        lines.extend(f"- {check}" for check in failed_checks)

    if atr_annotation.get("matched"):
        lines.append(f"ATR Match Count: {atr_annotation.get('count', 0)}")
        lines.append(f"ATR Max Severity: {atr_annotation.get('max_severity', 'none')}")

        rule_ids = atr_annotation.get("rule_ids")
        if isinstance(rule_ids, list) and rule_ids:
            lines.append(f"ATR Rule IDs: {', '.join(str(rule_id) for rule_id in rule_ids)}")

        matches = atr_annotation.get("matches")
        if isinstance(matches, list) and matches:
            lines.append("ATR Matches:")
            lines.extend(_format_atr_match_lines(matches))

            pattern_lines = _format_atr_pattern_lines(matches)
            if pattern_lines:
                lines.append("ATR Rule Patterns:")
                lines.extend(pattern_lines)

            snippet_lines = _format_atr_snippet_lines(matches)
            if snippet_lines:
                lines.append("Matched Content:")
                lines.extend(snippet_lines)
    else:
        lines.append("ATR Matches: none")

    lines.append("Safety Gate Details JSON:")
    lines.append(json.dumps(_build_details_payload(result), indent=2, sort_keys=True))

    return "\n".join(lines) + "\n"


