"""Template for new iFoundry agents using the numbered-step workflow style.

Copy this file into a new agent folder and replace placeholder logic.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from dataclasses import dataclass

from ifoundry.agents.common import log_step, log_substep

logger = logging.getLogger(__name__)

EXIT_SUCCESS = 0
EXIT_FAILURE = 1


@dataclass
class TemplateResult:
    """Example structured output from a multi-step workflow."""

    output: str


def create_parser() -> argparse.ArgumentParser:
    """Create parser for template workflow CLI."""
    parser = argparse.ArgumentParser(description="Template agent with numbered-step structure.")
    parser.add_argument("request", nargs="?", default="Sample request")
    return parser


async def run_workflow(request: str) -> TemplateResult:
    """Run an example 3-step workflow.

    Workflow steps:
    1. Parse incoming request
    2. Execute workflow logic
    3. Return final result
    """
    log_step(logger, 1, "Parse incoming request")
    normalized_request = request.strip()
    log_substep(logger, f"Request length: {len(normalized_request)}")

    log_step(logger, 2, "Execute workflow logic")
    output = f"Processed request: {normalized_request}"

    log_step(logger, 3, "Return final result")
    return TemplateResult(output=output)


def configure_runtime() -> None:
    """Set up runtime logging."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")


def main() -> int:
    """CLI entrypoint for template workflow."""
    configure_runtime()
    parser = create_parser()
    args = parser.parse_args()

    try:
        result = asyncio.run(run_workflow(args.request))
    except KeyboardInterrupt:
        print("Interrupted by user", file=sys.stderr)
        return 130
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return EXIT_FAILURE

    print(result.output)
    return EXIT_SUCCESS


if __name__ == "__main__":
    sys.exit(main())
