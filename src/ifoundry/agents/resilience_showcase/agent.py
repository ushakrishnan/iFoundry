"""Resilience showcase sample using native AGT features.

This module demonstrates a separate governance-focused sample that uses:
1. Native policy evaluation (PolicyEvaluator + PolicyDocument)
2. Circuit-breaker protection around an unstable tool
3. Governance audit logging to JSONL

Structure follows iFoundry conventions:
- `agent.py` orchestrates runtime and CLI flow
- `agt_routines.py` encapsulates governance helper routines
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from dotenv import load_dotenv

# Allow direct script execution without requiring package installation.
if __package__ is None or __package__ == "":
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from ifoundry.agents.common import log_step
# ============================================================================
# AGT ROUTINES: Import all governance/runtime controls from agt_routines.py
# These routines implement native policy checks, circuit breaker behavior,
# execution sandbox checks, MCP gateway enforcement, and kill switch flows.
# ============================================================================
from ifoundry.agents.resilience_showcase.agt_routines import (
    format_showcase_result,
    run_resilience_scenario,
)

logger = logging.getLogger(__name__)

EXIT_SUCCESS = 0
EXIT_FAILURE = 1
EXIT_ERROR = 2

_DEFAULT_MANIFEST = (
    Path(__file__).resolve().parents[4]
    / "policy"
    / "resilience_showcase_manifest.yaml"
)

_VARIATION_ENABLED_SCENARIOS = {"baseline", "full", "demo_walkthrough"}


def create_parser() -> argparse.ArgumentParser:
    """Create CLI parser for resilience showcase sample."""
    parser = argparse.ArgumentParser(
        description=(
            "Resilience showcase: policy, circuit breaker, execution sandboxing, "
            "MCP gateway, and kill switch"
        ),
    )
    parser.add_argument(
        "request",
        nargs="?",
        default="Search recent release notes and summarize top feature updates.",
        help="Input request to evaluate and execute.",
    )
    parser.add_argument(
        "--scenario",
        choices=[
            "baseline",
            "circuit_breaker",
            "recovery",
            "sandbox",
            "sandbox_demo",
            "mcp_gateway",
            "kill_switch",
            "full",
            "demo_walkthrough",
        ],
        default="full",
        help="Scenario profile to run (default: full).",
    )
    parser.add_argument(
        "--variation",
        choices=["success", "failure", "denial"],
        default=None,
        help=(
            "Optional variation profile for preconfigured scenarios only "
            f"({', '.join(sorted(_VARIATION_ENABLED_SCENARIOS))}). "
            "Use 'success' for normal operation, 'failure' for degraded service, "
            "or 'denial' for relaxed constraints."
        ),
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help=(
            "Preview exactly what will be sent and which control path will run, "
            "without executing runtime controls."
        ),
    )
    parser.add_argument(
        "--manifest",
        default=str(_DEFAULT_MANIFEST),
        help="Path to resilience showcase manifest YAML.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print machine-readable JSON output.",
    )
    return parser


def main() -> int:
    """Run resilience showcase sample CLI."""
    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    parser = create_parser()
    args = parser.parse_args()

    try:
        if args.variation and args.scenario not in _VARIATION_ENABLED_SCENARIOS:
            raise ValueError(
                "--variation is only supported for preconfigured scenarios: "
                + ", ".join(sorted(_VARIATION_ENABLED_SCENARIOS))
            )
        effective_variation = args.variation or "success"

        # ====================================================================
        # STEP 1: Execute selected resilience scenario via AGT routines
        # ====================================================================
        log_step(logger, 1, "Execute resilience showcase scenario")
        result = run_resilience_scenario(
            request_text=args.request,
            scenario=args.scenario,
            variation=effective_variation,
            dry_run=args.dry_run,
            manifest_path=Path(args.manifest).resolve(),
        )

        # ====================================================================
        # STEP 2: Format and print result via AGT routines
        # ====================================================================
        log_step(logger, 2, "Format resilience showcase output")
        if args.json:
            payload = {
                "scenario": result.scenario,
                "variation": result.variation,
                "dry_run": result.dry_run,
                "request_text": result.request_text,
                "inputs_sent": result.inputs_sent,
                "execution_plan": result.execution_plan,
                "policy_action": result.policy_action,
                "policy_reason": result.policy_reason,
                "policy_rule": result.policy_rule,
                "audit_log_path": result.audit_log_path,
                "steps": [
                    {
                        "name": step.name,
                        "domain": step.domain,
                        "decision": step.decision,
                        "reason": step.reason,
                        "circuit_state_before": step.circuit_state_before,
                        "circuit_state": step.circuit_state,
                        "failure_count": step.failure_count,
                        "used_fallback": step.used_fallback,
                        "output": step.output,
                    }
                    for step in result.steps
                ],
                "narrative": result.narrative,
                "walkthrough": result.walkthrough,
            }
            print(json.dumps(payload, indent=2, sort_keys=True))
        else:
            print(format_showcase_result(result))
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

    return EXIT_SUCCESS


if __name__ == "__main__":
    sys.exit(main())
