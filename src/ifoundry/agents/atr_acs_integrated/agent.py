"""ATR + ACS integrated agent: annotate with ATR, enforce ACS community rules.

This module follows iFoundry's agent conventions:
- `agent.py` contains workflow orchestration and CLI entrypoint
- `agt_routines.py` contains governance/policy helper routines
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

# ============================================================================
# BOOTSTRAP: Support direct script execution from repository root.
# This keeps local run/debug simple without requiring editable package install.
# ============================================================================
# Allow direct script execution without requiring package installation.
if __package__ is None or __package__ == "":
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from ifoundry.agents.common import log_step, log_substep

# ============================================================================
# AGT ROUTINES: Import AGT-specific governance and policy orchestration helpers.
# These functions handle ATR annotation, ACS context mapping, community-policy
# evaluation, and final decision composition for this integrated workflow.
# ============================================================================
from ifoundry.agents.atr_acs_integrated.agt_routines import (
    annotate_with_atr,
    compose_integrated_decision,
    evaluate_community_rules,
    extract_policy_target,
    load_manifest,
    map_atr_to_acs_context,
)

logger = logging.getLogger(__name__)

EXIT_SUCCESS = 0
EXIT_FAILURE = 1
EXIT_ERROR = 2

_DEFAULT_MANIFEST = (
    Path(__file__).resolve().parents[4]
    / "policy"
    / "atr_acs_integrated_manifest.yaml"
)

_DEFAULT_SAMPLE_DIR = (
    Path(__file__).resolve().parents[4]
    / "policy"
    / "samples"
)


@dataclass
class IntegratedPipelineResult:
    """Structured output for ATR + ACS integrated pipeline."""

    event: dict[str, object]
    policy_target: str
    atr_annotation: dict[str, object]
    acs_context: dict[str, object]
    acs_result: dict[str, object]
    final_decision: str
    explanation: str


# ============================================================================
# CLI PARSER: Define supported runtime inputs and sample-mode switches.
# ============================================================================
def create_parser() -> argparse.ArgumentParser:
    """Create CLI parser for integrated ATR + ACS pipeline."""
    parser = argparse.ArgumentParser(
        description="Integrated ATR annotation + ACS community policy evaluation",
    )
    parser.add_argument(
        "--event-json",
        help="Inline JSON event payload. If omitted, use --event-file or manifest samples.",
    )
    parser.add_argument(
        "--event-file",
        help="Path to event JSON file containing one event object.",
    )
    parser.add_argument(
        "--text",
        help="Plain text input to evaluate without building full JSON manually.",
    )
    parser.add_argument(
        "--event-type",
        default="user_prompt",
        choices=["user_prompt", "tool_registration", "tool_output"],
        help="Event type used with --text (default: user_prompt).",
    )
    parser.add_argument(
        "--manifest",
        default=str(_DEFAULT_MANIFEST),
        help="Path to integrated policy manifest YAML in root policy folder.",
    )
    parser.add_argument(
        "--sample",
        choices=["benign", "suspicious", "malicious"],
        help="Run one named sample from policy/samples/<name>.json.",
    )
    parser.add_argument(
        "--sample-file",
        help="Path to sample JSON event file. Overrides --sample when provided.",
    )
    return parser


# ============================================================================
# EVENT RESOLUTION: Normalize event source from inline JSON, file, or samples.
# ============================================================================
def _resolve_event(args: argparse.Namespace, manifest: dict[str, object]) -> dict[str, object]:
    """Resolve one event from CLI args, external sample file, or sample name."""
    _ = manifest

    if args.event_json:
        return json.loads(args.event_json)

    if args.event_file:
        payload = Path(args.event_file).read_text(encoding="utf-8")
        return json.loads(payload)

    if args.text:
        return {
            "event_type": args.event_type,
            "input_text": args.text,
        }

    if args.sample_file:
        payload = Path(args.sample_file).read_text(encoding="utf-8")
        return json.loads(payload)

    sample_name = args.sample or "benign"
    sample_path = _DEFAULT_SAMPLE_DIR / f"{sample_name}.json"
    if not sample_path.exists():
        raise ValueError(
            f"Sample '{sample_name}' not found at {sample_path}. "
            "Use --sample-file or --text for custom input."
        )

    payload = sample_path.read_text(encoding="utf-8")
    event = json.loads(payload)
    if not isinstance(event, dict):
        raise ValueError(f"Sample '{sample_name}' is not a valid event mapping")
    return event


# ============================================================================
# WORKFLOW ORCHESTRATION: Run full ATR + ACS integrated governance pipeline.
# ============================================================================
def run_integrated_pipeline(event: dict[str, object], manifest_path: Path) -> IntegratedPipelineResult:
    """Run end-to-end ATR + ACS pipeline for one event.

    Workflow steps:
    1. Load integrated manifest and extract policy target
    2. Run ATR annotation (external pyatr engine)
    3. Map ATR output into ACS community-rule context
    4. Evaluate ACS community policy rules
    5. Compose final decision (allow/block/escalate)
    """
    manifest = load_manifest(manifest_path)

    atr_cfg = manifest.get("atr", {})
    acs_cfg = manifest.get("acs", {})
    escalation_cfg = manifest.get("escalation", {})

    if not isinstance(atr_cfg, dict) or not isinstance(acs_cfg, dict) or not isinstance(escalation_cfg, dict):
        raise ValueError("Manifest sections atr/acs/escalation must be mappings")

    # ========================================================================
    # STEP 1: Load manifest and extract policy target from event input
    # ========================================================================
    log_step(logger, 1, "Load manifest and extract policy target")
    policy_input_field = str(atr_cfg.get("policy_input_field", "input_text"))
    policy_target = extract_policy_target(event, policy_input_field)
    log_substep(logger, f"Policy target field: {policy_input_field}")

    # ========================================================================
    # STEP 2: Run ATR annotation using external pyatr OSS engine
    # ========================================================================
    log_step(logger, 2, "Run ATR annotation")
    annotation = annotate_with_atr(
        policy_target,
        min_severity=str(atr_cfg.get("min_severity", "medium")),
        rules_dir=(str(atr_cfg.get("rules_dir", "")).strip() or None),
    )
    log_substep(logger, f"ATR matches: {annotation.count}, max severity: {annotation.max_severity}")

    # ========================================================================
    # STEP 3: Map ATR output to ACS policy input context fields
    # ========================================================================
    log_step(logger, 3, "Map ATR output into ACS context")
    acs_context = map_atr_to_acs_context(event, annotation)

    # ========================================================================
    # STEP 4: Evaluate ACS community rules against mapped context
    # ========================================================================
    log_step(logger, 4, "Evaluate ACS community rules")
    policy_path_value = str(acs_cfg.get("policy_path", "")).strip()
    policy_path = (manifest_path.parent / policy_path_value).resolve()
    # AGT CALL: invoke community policy evaluation over ACS-mapped context.
    acs_result = evaluate_community_rules(acs_context, policy_path=policy_path)
    log_substep(logger, f"Community policy action: {acs_result.action}")

    # ========================================================================
    # STEP 5: Compose final allow/block/escalate decision
    # ========================================================================
    log_step(logger, 5, "Compose integrated final decision")
    escalate_levels = escalation_cfg.get("escalate_on_severity", ["high"])
    if not isinstance(escalate_levels, list):
        raise ValueError("escalation.escalate_on_severity must be a list")

    final = compose_integrated_decision(
        annotation,
        acs_result,
        escalate_on_severity=[str(value) for value in escalate_levels],
    )

    return IntegratedPipelineResult(
        event=event,
        policy_target=policy_target,
        atr_annotation={
            "matched": annotation.matched,
            "count": annotation.count,
            "max_severity": annotation.max_severity,
            "rule_ids": annotation.rule_ids,
            "matches": annotation.matches,
        },
        acs_context=acs_context,
        acs_result={
            "action": acs_result.action,
            "rule_name": acs_result.rule_name,
            "message": acs_result.message,
        },
        final_decision=final.decision,
        explanation=final.explanation,
    )


# ============================================================================
# OUTPUT FORMATTER: Convert structured pipeline result into readable JSON.
# ============================================================================
def format_result(result: IntegratedPipelineResult) -> str:
    """Format integrated pipeline output for CLI display."""
    payload = {
        "event": result.event,
        "atr_annotation": result.atr_annotation,
        "acs_context": result.acs_context,
        "acs_result": result.acs_result,
        "final_decision": result.final_decision,
        "explanation": result.explanation,
    }
    return json.dumps(payload, indent=2)


# ============================================================================
# RUNTIME SETUP: Load environment and initialize consistent logging format.
# ============================================================================
def configure_runtime() -> None:
    """Configure environment and logging."""
    load_dotenv()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    )


# ============================================================================
# ENTRYPOINT: Parse args, execute pipeline, and map failures to exit codes.
# ============================================================================
def main() -> int:
    """Run ATR + ACS integrated agent CLI."""
    configure_runtime()
    parser = create_parser()
    args = parser.parse_args()

    try:
        manifest_path = Path(args.manifest).resolve()
        manifest = load_manifest(manifest_path)
        event = _resolve_event(args, manifest)
        result = run_integrated_pipeline(event, manifest_path)
    except KeyboardInterrupt:
        print("Interrupted by user", file=sys.stderr)
        return 130
    except ValueError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except ImportError as exc:
        print(f"Dependency error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return EXIT_FAILURE

    print(format_result(result))
    return EXIT_SUCCESS


if __name__ == "__main__":
    sys.exit(main())
