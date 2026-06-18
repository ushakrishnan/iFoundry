"""AGT routines for ATR + ACS integrated agent.

This module isolates:
- ATR annotation using external `pyatr` OSS engine
- Mapping ATR output into ACS policy-evaluation context
- Community-rule policy loading/evaluation using AGT policy engine
- Final decision composition (allow/block/escalate)
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from agent_os.policies.evaluator import PolicyEvaluator
from agent_os.policies.schema import PolicyDocument

logger = logging.getLogger(__name__)

_SEVERITY_RANK = {
    "low": 0,
    "medium": 1,
    "high": 2,
    "critical": 3,
}

_DEFAULT_MANIFEST = (
    Path(__file__).resolve().parents[4]
    / "policy"
    / "atr_acs_integrated_manifest.yaml"
)
_ATR_RULE_CATALOG_PATH = (
    Path(__file__).resolve().parents[4]
    / "info"
    / "misc"
    / "agt-source"
    / "atr-community-rules"
    / "atr_community_policy_full.yaml"
)


@dataclass
class AtrAnnotation:
    """Normalized ATR annotation generated from pyatr matches."""

    matched: bool
    count: int
    max_severity: str | None
    rule_ids: list[str]
    matches: list[dict[str, str]]


@dataclass
class AcsCommunityResult:
    """Normalized community-policy decision from ACS policy engine."""

    action: str
    rule_name: str | None
    message: str | None


@dataclass
class IntegratedDecision:
    """Final integrated decision from ATR + ACS layers."""

    decision: str
    explanation: str


# ---------------------------------------------------------------------------
# Manifest helpers
# ---------------------------------------------------------------------------
def load_manifest(manifest_path: Path | None = None) -> dict[str, Any]:
    """Load integrated demo manifest config."""
    path = manifest_path or _DEFAULT_MANIFEST
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Manifest is not a mapping: {path}")
    return data


# ---------------------------------------------------------------------------
# Policy-target extraction helpers
# ---------------------------------------------------------------------------
def extract_policy_target(event: dict[str, Any], policy_input_field: str) -> str:
    """Extract policy target text from event according to manifest mapping."""
    value = event.get(policy_input_field, "")
    if isinstance(value, str):
        return value
    return json.dumps(value, sort_keys=True, default=str)


# ---------------------------------------------------------------------------
# ATR runtime dependency helper
# ---------------------------------------------------------------------------
def _require_pyatr_scan() -> Any:
    """Import pyatr lazily to keep import failures explicit and actionable."""
    try:
        from pyatr import scan as atr_scan
    except ImportError as exc:  # pragma: no cover - exercised in integration usage
        raise ImportError(
            "Missing dependency 'pyatr'. Install with: pip install pyatr"
        ) from exc
    return atr_scan


# ---------------------------------------------------------------------------
# ATR annotation stage
# ---------------------------------------------------------------------------
def annotate_with_atr(
    policy_target: str,
    *,
    min_severity: str,
    rules_dir: str | None,
) -> AtrAnnotation:
    """Run external ATR scanner and normalize match output."""
    scan = _require_pyatr_scan()

    threshold = _SEVERITY_RANK.get(min_severity, _SEVERITY_RANK["medium"])
    matches = scan(policy_target, rules_dir=rules_dir or None)
    hits = [m for m in matches if _SEVERITY_RANK.get(m.severity, 0) >= threshold]

    max_severity = None
    if hits:
        max_severity = max(hits, key=lambda m: _SEVERITY_RANK.get(m.severity, 0)).severity

    return AtrAnnotation(
        matched=bool(hits),
        count=len(hits),
        max_severity=max_severity,
        rule_ids=[m.rule_id for m in hits],
        matches=[_build_atr_match_payload(m) for m in hits[:10]],
    )


def _build_atr_match_payload(match: Any) -> dict[str, str]:
    """Build a normalized ATR match payload, preserving snippets when available."""
    payload = {
        "rule_id": str(match.rule_id),
        "title": str(match.title),
        "severity": str(match.severity),
    }

    pattern = _lookup_atr_rule_pattern(str(match.rule_id))
    if pattern:
        payload["pattern"] = pattern

    snippet = _extract_atr_match_snippet(match)
    if snippet:
        payload["snippet"] = snippet

    return payload


def _extract_atr_match_snippet(match: Any) -> str | None:
    """Extract a concise matched-text snippet from an ATR match when exposed by pyatr."""
    for field_name in ("snippet", "matched_text", "excerpt", "text", "match_text"):
        value = getattr(match, field_name, None)
        if isinstance(value, str) and value.strip():
            return value.strip()

    return None


@lru_cache(maxsize=1)
def _load_atr_rule_catalog() -> dict[str, str]:
    """Load local mirrored ATR rule patterns keyed by normalized rule id."""
    if not _ATR_RULE_CATALOG_PATH.exists():
        return {}

    payload = yaml.safe_load(_ATR_RULE_CATALOG_PATH.read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        return {}

    catalog: dict[str, str] = {}
    for item in payload:
        if not isinstance(item, dict):
            continue

        name = item.get("name")
        condition = item.get("condition")
        if not isinstance(name, str) or not isinstance(condition, dict):
            continue

        value = condition.get("value")
        if not isinstance(value, str) or not value.strip():
            continue

        catalog[name.strip().upper()] = value.strip()

    return catalog


def _lookup_atr_rule_pattern(rule_id: str) -> str | None:
    """Resolve the local mirrored regex/pattern text for an ATR rule id when available."""
    return _load_atr_rule_catalog().get(rule_id.strip().upper())


# ---------------------------------------------------------------------------
# ACS context mapping stage
# ---------------------------------------------------------------------------
def map_atr_to_acs_context(event: dict[str, Any], annotation: AtrAnnotation) -> dict[str, Any]:
    """Map incoming event + ATR output into ACS community-policy context.

    Mapping strategy follows atr-community-rules field conventions:
    - user_prompt -> user_input
    - tool_registration -> tool_description
    - tool_output -> tool_response
    """
    event_type = str(event.get("event_type", "user_prompt"))
    input_text = str(event.get("input_text", ""))

    context: dict[str, Any] = {
        "event_type": event_type,
        "atr_matched": annotation.matched,
        "atr_count": annotation.count,
        "atr_max_severity": annotation.max_severity or "none",
        "atr_rule_ids": annotation.rule_ids,
    }

    if event_type == "tool_registration":
        context["tool_description"] = input_text
    elif event_type == "tool_output":
        context["tool_response"] = input_text
    else:
        context["user_input"] = input_text

    return context


# ---------------------------------------------------------------------------
# AGT policy engine loader
# ---------------------------------------------------------------------------
def load_community_evaluator(policy_path: Path) -> PolicyEvaluator:
    """Load ACS-compatible community policy YAML into PolicyEvaluator."""
    # AGT call: parse YAML into AGT PolicyDocument model.
    payload = yaml.safe_load(policy_path.read_text(encoding="utf-8"))
    # AGT call: construct PolicyDocument consumed by PolicyEvaluator.
    policy = PolicyDocument(**payload)
    # AGT call: build PolicyEvaluator for runtime decision checks.
    return PolicyEvaluator(policies=[policy])


# ---------------------------------------------------------------------------
# AGT policy evaluation stage
# ---------------------------------------------------------------------------
def evaluate_community_rules(
    context: dict[str, Any],
    *,
    policy_path: Path,
) -> AcsCommunityResult:
    """Evaluate mapped context against community rules."""
    # AGT call: load evaluator from ACS/AGT policy document.
    evaluator = load_community_evaluator(policy_path)
    # AGT call: evaluate mapped context against active rules.
    result = evaluator.evaluate(context)

    return AcsCommunityResult(
        action=str(result.action),
        rule_name=getattr(result, "rule_name", None),
        message=getattr(result, "message", None),
    )


# ---------------------------------------------------------------------------
# Final decision composition stage
# ---------------------------------------------------------------------------
def compose_integrated_decision(
    annotation: AtrAnnotation,
    community_result: AcsCommunityResult,
    *,
    escalate_on_severity: list[str],
) -> IntegratedDecision:
    """Compose final decision from ATR and ACS community verdicts.

    Decision model:
    - block: community rules deny, or ATR critical severity
    - escalate: ATR matched and max severity configured for escalation
    - allow: no deny/escalate conditions matched
    """
    if community_result.action == "deny":
        reason = community_result.message or "Community rule denied request"
        return IntegratedDecision(decision="block", explanation=reason)

    if annotation.max_severity == "critical":
        return IntegratedDecision(
            decision="block",
            explanation="ATR critical-severity match requires immediate block",
        )

    if annotation.matched and annotation.max_severity in escalate_on_severity:
        return IntegratedDecision(
            decision="escalate",
            explanation=(
                "ATR match severity requires manual review before execution "
                f"(severity={annotation.max_severity})"
            ),
        )

    return IntegratedDecision(
        decision="allow",
        explanation="No blocking community rules and no escalated ATR severity",
    )
