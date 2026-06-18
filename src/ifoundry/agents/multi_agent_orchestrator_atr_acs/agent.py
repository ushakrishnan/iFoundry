"""Integrated sample: Multi-Agent Orchestrator + ATR + ACS policy gate.

This module composes two existing systems into one execution path:
1. Multi-agent orchestration (FAQ + writer-reviewer)
2. ATR+ACS policy gate over orchestrator output

Structure follows iFoundry conventions:
- `agent.py` orchestrates runtime and CLI flow
- `agt_routines.py` encapsulates policy-gate helper routines
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from pathlib import Path

from dotenv import load_dotenv

# Allow direct script execution without requiring package installation.
if __package__ is None or __package__ == "":
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from ifoundry.agents.common import log_step, log_substep

# ============================================================================
# AGT ROUTINES: Import integrated policy gate helpers from agt_routines.py.
# These functions evaluate orchestrator output through ATR+ACS checks.
# ============================================================================
from ifoundry.agents.multi_agent_orchestrator_atr_acs.agt_routines import (
    evaluate_orchestrator_output,
    format_safety_gate_note,
)

# ============================================================================
# ORCHESTRATOR IMPORTS: Reuse the existing production orchestrator engine.
# ============================================================================
from ifoundry.agents.multi_agent_orchestrator.agent import (
    build_chat_client,
    configure_runtime,
    format_final_output,
    orchestrate,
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


def create_parser() -> argparse.ArgumentParser:
    """Create CLI parser for integrated orchestrator + ATR+ACS sample."""
    parser = argparse.ArgumentParser(
        description="Integrated sample: orchestrator output gated by ATR+ACS policy checks.",
    )
    parser.add_argument(
        "request",
        nargs="?",
        default=(
            "Write a product launch email for a new analytics dashboard, "
            "but first research what features we highlight."
        ),
        help="User request for orchestrator processing.",
    )
    parser.add_argument(
        "--manifest",
        default=str(_DEFAULT_MANIFEST),
        help="ATR+ACS manifest path used by integrated safety gate.",
    )
    parser.add_argument(
        "--event-type",
        default="tool_output",
        choices=["user_prompt", "tool_registration", "tool_output"],
        help="Event type used to evaluate orchestrator output through ATR+ACS.",
    )
    return parser


async def run_integrated_sample(
    request: str,
    *,
    manifest_path: Path,
    event_type: str,
) -> str:
    """Run orchestrator and policy gate as one integrated flow."""

    # ========================================================================
    # STEP 1: Execute multi-agent orchestrator on user request
    # ========================================================================
    log_step(logger, 1, "Execute multi-agent orchestrator")
    client = build_chat_client()
    result = await orchestrate(request, client)
    orchestrator_output = format_final_output(result)

    # ========================================================================
    # STEP 2: Evaluate orchestrator output via ATR+ACS policy gate
    # ========================================================================
    log_step(logger, 2, "Evaluate output via ATR+ACS safety gate")
    gate = evaluate_orchestrator_output(
        result.final_output,
        event_type=event_type,
        manifest_path=manifest_path,
    )
    log_substep(logger, f"ATR+ACS gate decision: {gate.final_decision}")

    # ========================================================================
    # STEP 3: Compose final integrated output and decision note
    # ========================================================================
    log_step(logger, 3, "Compose final integrated output")
    output = orchestrator_output
    output += format_safety_gate_note(gate)

    if gate.final_decision == "block":
        output += "\n[INTEGRATED RESULT] Blocked by ATR+ACS policy gate.\n"
    elif gate.final_decision == "escalate":
        output += "\n[INTEGRATED RESULT] Escalated for manual review.\n"
    else:
        output += "\n[INTEGRATED RESULT] Passed integrated policy gate.\n"

    return output


def main() -> int:
    """Run integrated orchestrator + ATR+ACS sample CLI."""
    load_dotenv()
    configure_runtime()
    parser = create_parser()
    args = parser.parse_args()

    try:
        output = asyncio.run(
            run_integrated_sample(
                args.request,
                manifest_path=Path(args.manifest).resolve(),
                event_type=args.event_type,
            )
        )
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

    print(output)
    return EXIT_SUCCESS


if __name__ == "__main__":
    sys.exit(main())
