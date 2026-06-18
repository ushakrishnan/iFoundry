"""ATR + Rego integrated agent: annotate with ATR, enforce Rego community rules.

This module follows iFoundry's agent conventions:
- `agent.py` contains workflow orchestration and CLI entrypoint
- `agt_routines.py` contains governance and policy helper routines
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

# Allow direct script execution without requiring package installation.
if __package__ is None or __package__ == "":
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from ifoundry.agents.common import log_step, log_substep
from ifoundry.agents.atr_acs_rego.agt_routines import (
    annotate_with_atr,
    build_result_payload,
    compose_rego_integrated_decision,
    evaluate_rego_community_rules,
    extract_policy_target,
    format_result,
    load_manifest,
    load_rego_signals,
    map_atr_to_rego_context,
)

logger = logging.getLogger(__name__)

EXIT_SUCCESS = 0
EXIT_FAILURE = 1
EXIT_ERROR = 2

_DEFAULT_MANIFEST = (
    Path(__file__).resolve().parents[4]
    / "policy"
    / "atr_acs_rego_manifest.yaml"
)

_DEFAULT_SAMPLE_DIR = (
    Path(__file__).resolve().parents[4]
    / "policy"
    / "samples"
)


@dataclass
class RegoPipelineResult:
    """Structured output for ATR + Rego integrated pipeline."""

    payload: dict[str, object]


def create_parser() -> argparse.ArgumentParser:
    """Create CLI parser for integrated ATR + Rego pipeline."""
    parser = argparse.ArgumentParser(
        description="Integrated ATR annotation + Rego community policy evaluation",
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
        help="Path to integrated Rego manifest YAML in root policy folder.",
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


def _resolve_event(args: argparse.Namespace) -> dict[str, object]:
    """Resolve one event from CLI args, external sample file, or sample name."""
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


def run_integrated_pipeline(event: dict[str, object], manifest_path: Path) -> RegoPipelineResult:
    """Run end-to-end ATR + Rego pipeline for one event.

    Workflow steps:
    1. Load integrated manifest and extract policy target
    2. Run ATR annotation
    3. Normalize event data into Rego signals and context
    4. Evaluate Rego policy backend
    5. Compose final decision (allow/block/escalate)
    """
    manifest = load_manifest(manifest_path)

    atr_cfg = manifest.get("atr", {})
    rego_cfg = manifest.get("rego", {})
    escalation_cfg = manifest.get("escalation", {})

    if not isinstance(atr_cfg, dict) or not isinstance(rego_cfg, dict) or not isinstance(escalation_cfg, dict):
        raise ValueError("Manifest sections atr/rego/escalation must be mappings")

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
    # STEP 3: Normalize event data into Rego signals and context
    # ========================================================================
    log_step(logger, 3, "Normalize event data into Rego signals")
    signal_metadata_path = (manifest_path.parent / str(rego_cfg.get("signal_metadata_path", "")).strip()).resolve()
    signals = load_rego_signals(signal_metadata_path)
    rego_context = map_atr_to_rego_context(event, annotation, signals)
    log_substep(logger, f"Matched normalized signals: {len(rego_context.get('matched_signals', []))}")

    # ========================================================================
    # STEP 4: Evaluate native policy engine against normalized context
    # ========================================================================
    log_step(logger, 4, "Evaluate community rules with native policy engine")
    native_policy_path = (manifest_path.parent / str(rego_cfg.get("native_policy_path", "")).strip()).resolve()
    rego_result = evaluate_rego_community_rules(
        rego_context,
        native_policy_path=native_policy_path,
        signals=signals,
    )
    log_substep(logger, f"Native policy action: {rego_result.action}")

    # ========================================================================
    # STEP 5: Compose final allow/block/escalate decision
    # ========================================================================
    log_step(logger, 5, "Compose integrated final decision")
    escalate_levels = escalation_cfg.get("escalate_on_severity", ["high"])
    if not isinstance(escalate_levels, list):
        raise ValueError("escalation.escalate_on_severity must be a list")

    final = compose_rego_integrated_decision(
        annotation,
        rego_result,
        escalate_on_severity=[str(value) for value in escalate_levels],
    )

    payload = build_result_payload(
        event=event,
        policy_target=policy_target,
        annotation=annotation,
        rego_context=rego_context,
        rego_result=rego_result,
        final_decision=final,
    )
    return RegoPipelineResult(payload=payload)


def main() -> int:
    """Run the integrated ATR + Rego sample CLI."""
    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    parser = create_parser()
    args = parser.parse_args()

    try:
        result = run_integrated_pipeline(_resolve_event(args), Path(args.manifest).resolve())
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

    print(format_result(result.payload))
    return EXIT_SUCCESS


if __name__ == "__main__":
    sys.exit(main())
