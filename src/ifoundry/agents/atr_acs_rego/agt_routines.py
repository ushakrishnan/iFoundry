"""AGT routines for ATR + Rego integrated agent.

This module isolates:
- ATR annotation using the shared external `pyatr` OSS engine
- Signal normalization for builtin-friendly Rego evaluation
- Rego policy loading and decision mapping through AGT's policy evaluator
- Final decision composition (allow/block/escalate)
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from agent_os.policies import PolicyDocument, PolicyEvaluator

from ifoundry.agents.atr_acs_integrated.agt_routines import (
    AtrAnnotation,
    annotate_with_atr,
    compose_integrated_decision,
    extract_policy_target,
)

_DEFAULT_MANIFEST = (
    Path(__file__).resolve().parents[4]
    / "policy"
    / "atr_acs_rego_manifest.yaml"
)


@dataclass
class RegoSignal:
    """Metadata describing one normalized detection signal."""

    flag: str
    name: str
    title: str
    source_field: str
    pattern: str
    message: str


@dataclass
class RegoCommunityResult:
    """Normalized Rego policy decision for the integrated demo."""

    action: str
    rule_name: str | None
    message: str | None
    backend: str
    mode: str
    matched_signal: str | None


@dataclass
class RegoIntegratedDecision:
    """Final integrated decision returned from the Rego sample."""

    decision: str
    explanation: str


def load_manifest(manifest_path: Path | None = None) -> dict[str, Any]:
    """Load Rego sample manifest config."""
    path = manifest_path or _DEFAULT_MANIFEST
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Manifest is not a mapping: {path}")
    return data


def load_rego_signals(signal_metadata_path: Path) -> list[RegoSignal]:
    """Load signal metadata used for normalization and user-facing diagnostics."""
    payload = yaml.safe_load(signal_metadata_path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"Signal metadata is not a mapping: {signal_metadata_path}")

    raw_signals = payload.get("signals", [])
    if not isinstance(raw_signals, list):
        raise ValueError("Signal metadata file must contain a 'signals' list")

    signals: list[RegoSignal] = []
    for item in raw_signals:
        if not isinstance(item, dict):
            raise ValueError("Each signal metadata item must be a mapping")
        signals.append(
            RegoSignal(
                flag=str(item["flag"]),
                name=str(item["name"]),
                title=str(item["title"]),
                source_field=str(item["source_field"]),
                pattern=str(item["pattern"]),
                message=str(item["message"]),
            )
        )
    return signals


def map_atr_to_rego_context(
    event: dict[str, Any],
    annotation: AtrAnnotation,
    signals: list[RegoSignal],
) -> dict[str, Any]:
    """Map the event and ATR output into a Rego-friendly evaluation context."""
    event_type = str(event.get("event_type", "user_prompt"))
    input_text = str(event.get("input_text", ""))

    context: dict[str, Any] = {
        "event_type": event_type,
        "atr_matched": annotation.matched,
        "atr_count": annotation.count,
        "atr_max_severity": annotation.max_severity or "none",
        "atr_rule_ids": annotation.rule_ids,
        "matched_signals": [],
    }

    if event_type == "tool_registration":
        context["tool_description"] = input_text
    elif event_type == "tool_output":
        context["tool_response"] = input_text
    else:
        context["user_input"] = input_text

    matched_signals: list[str] = []
    for signal in signals:
        source_value = str(context.get(signal.source_field, ""))
        matched = bool(re.search(signal.pattern, source_value))
        context[signal.flag] = matched
        if matched:
            matched_signals.append(signal.flag)

    context["matched_signals"] = matched_signals
    return context


def load_rego_evaluator(
    *,
    native_policy_path: Path,
) -> PolicyEvaluator:
    """Build a PolicyEvaluator from a native PolicyDocument YAML."""
    payload = yaml.safe_load(native_policy_path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"Native policy file is not a mapping: {native_policy_path}")

    policy = PolicyDocument(**payload)
    return PolicyEvaluator(policies=[policy])


def evaluate_rego_community_rules(
    context: dict[str, Any],
    *,
    native_policy_path: Path,
    signals: list[RegoSignal],
) -> RegoCommunityResult:
    """Evaluate normalized context against the native policy engine."""
    evaluator = load_rego_evaluator(
        native_policy_path=native_policy_path,
    )
    result = evaluator.evaluate(context)

    matched_signal = next(
        (signal for signal in signals if bool(context.get(signal.flag))),
        None,
    )

    message = getattr(result, "reason", None)
    rule_name = getattr(result, "matched_rule", None)
    if matched_signal is not None:
        message = matched_signal.message
        rule_name = matched_signal.name

    return RegoCommunityResult(
        action=str(result.action),
        rule_name=rule_name,
        message=message,
        backend="native",
        mode="native",
        matched_signal=matched_signal.flag if matched_signal is not None else None,
    )


def compose_rego_integrated_decision(
    annotation: AtrAnnotation,
    rego_result: RegoCommunityResult,
    *,
    escalate_on_severity: list[str],
) -> RegoIntegratedDecision:
    """Compose final decision from ATR and Rego policy verdicts."""
    decision = compose_integrated_decision(
        annotation,
        rego_result,
        escalate_on_severity=escalate_on_severity,
    )
    return RegoIntegratedDecision(
        decision=decision.decision,
        explanation=decision.explanation,
    )


def build_result_payload(
    *,
    event: dict[str, Any],
    policy_target: str,
    annotation: AtrAnnotation,
    rego_context: dict[str, Any],
    rego_result: RegoCommunityResult,
    final_decision: RegoIntegratedDecision,
) -> dict[str, Any]:
    """Build a JSON-friendly response payload for the CLI output."""
    return {
        "event": event,
        "policy_target": policy_target,
        "atr_annotation": {
            "matched": annotation.matched,
            "count": annotation.count,
            "max_severity": annotation.max_severity,
            "rule_ids": annotation.rule_ids,
            "matches": annotation.matches,
        },
        "rego_context": rego_context,
        "rego_result": {
            "action": rego_result.action,
            "rule_name": rego_result.rule_name,
            "message": rego_result.message,
            "backend": rego_result.backend,
            "mode": rego_result.mode,
            "matched_signal": rego_result.matched_signal,
        },
        "final_decision": final_decision.decision,
        "explanation": final_decision.explanation,
    }


def format_result(payload: dict[str, Any]) -> str:
    """Format the Rego integrated result for CLI display."""
    return json.dumps(payload, indent=2, sort_keys=True)
