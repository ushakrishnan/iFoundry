"""Daily Azure auth bootstrap for this workspace.

What it does:
1. Logs you into the expected tenant.
2. Optionally sets a target subscription.
3. Validates a Cognitive Services access token can be issued.
4. Prints active account context for quick verification.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from dotenv import load_dotenv

EXIT_SUCCESS = 0
EXIT_FAILURE = 1
EXIT_CONFIG_ERROR = 2

TOKEN_RESOURCE = "https://cognitiveservices.azure.com"
AZ_CLI = shutil.which("az.cmd") or shutil.which("az")


def create_parser() -> argparse.ArgumentParser:
    """Create CLI parser."""
    parser = argparse.ArgumentParser(
        description="Start-of-day Azure login helper for AIFoundryAgent."
    )
    parser.add_argument(
        "--tenant",
        default=None,
        help="Tenant ID for az login. Defaults to AZURE_TENANT_ID from .env.",
    )
    parser.add_argument(
        "--subscription",
        default=None,
        help="Subscription ID or name to set after login.",
    )
    parser.add_argument(
        "--device-code",
        action="store_true",
        help="Use device code flow instead of browser login.",
    )
    parser.add_argument(
        "--skip-login",
        action="store_true",
        help="Skip az login and only set/show context + token check.",
    )
    parser.add_argument(
        "--skip-token-check",
        action="store_true",
        help="Skip access token validation.",
    )
    return parser


def run_command(cmd: list[str], *, check: bool = True) -> subprocess.CompletedProcess[str]:
    """Run shell command and return CompletedProcess with text output."""
    if not AZ_CLI:
        raise FileNotFoundError("Azure CLI executable not found")
    if cmd and cmd[0] == "az":
        cmd = [AZ_CLI, *cmd[1:]]
    return subprocess.run(cmd, check=check, capture_output=True, text=True)


def ensure_az_cli() -> bool:
    """Return True when Azure CLI is available."""
    return AZ_CLI is not None


def load_repo_env() -> None:
    """Load .env from repository root if available."""
    repo_root = Path(__file__).resolve().parents[1]
    env_file = repo_root / ".env"
    if env_file.exists():
        load_dotenv(dotenv_path=env_file, override=False)


def resolve_tenant(cli_tenant: str | None) -> str:
    """Resolve tenant ID using CLI flag, .env, or default."""
    return (
        cli_tenant
        or os.getenv("AZURE_TENANT_ID")
        or ""
    )


def resolve_subscription(cli_subscription: str | None) -> str:
    """Resolve subscription using CLI flag, .env, or default."""
    return (
        cli_subscription
        or os.getenv("AZURE_SUBSCRIPTION_ID")
        or ""
    )


def az_login(tenant: str, device_code: bool) -> None:
    """Run Azure CLI login for tenant."""
    if not AZ_CLI:
        raise FileNotFoundError("Azure CLI executable not found")
    cmd = [AZ_CLI, "login", "--tenant", tenant]
    if device_code:
        cmd.append("--use-device-code")
    print(f"Running: {' '.join(cmd)}")
    subprocess.run(cmd, check=True)


def set_subscription(subscription: str | None) -> None:
    """Set active subscription when provided."""
    if not subscription:
        return
    cmd = ["az", "account", "set", "--subscription", subscription]
    print(f"Running: {' '.join(cmd)}")
    run_command(cmd)


def print_account_context() -> None:
    """Print current Azure account context."""
    result = run_command(
        [
            "az",
            "account",
            "show",
            "--query",
            "{tenantId:tenantId,subscriptionId:id,name:name,user:user.name}",
            "-o",
            "json",
        ]
    )
    payload = json.loads(result.stdout)
    print("\nActive Azure context:")
    print(json.dumps(payload, indent=2))


def verify_token() -> None:
    """Validate a Cognitive Services token can be issued."""
    result = run_command(
        [
            "az",
            "account",
            "get-access-token",
            "--resource",
            TOKEN_RESOURCE,
            "--query",
            "{tenant:tenant,expiresOn:expiresOn}",
            "-o",
            "json",
        ]
    )
    payload = json.loads(result.stdout)
    print("\nToken check:")
    print(json.dumps(payload, indent=2))


def main() -> int:
    """Main entry point."""
    load_repo_env()
    args = create_parser().parse_args()

    if not ensure_az_cli():
        print("Error: Azure CLI 'az' is not available on PATH.", file=sys.stderr)
        return EXIT_CONFIG_ERROR

    tenant = resolve_tenant(args.tenant)
    if not tenant:
        print(
            "Error: No tenant configured. Set AZURE_TENANT_ID in .env, "
            "or pass --tenant.",
            file=sys.stderr,
        )
        return EXIT_CONFIG_ERROR

    print(f"Target tenant: {tenant}")

    try:
        if not args.skip_login:
            az_login(tenant=tenant, device_code=args.device_code)

        set_subscription(resolve_subscription(args.subscription))
        print_account_context()

        if not args.skip_token_check:
            verify_token()

        print("\nDone. You can run the app now.")
        return EXIT_SUCCESS

    except subprocess.CalledProcessError as exc:
        print("Azure CLI command failed.", file=sys.stderr)
        if exc.stdout:
            print(exc.stdout, file=sys.stderr)
        if exc.stderr:
            print(exc.stderr, file=sys.stderr)
        return EXIT_FAILURE
    except KeyboardInterrupt:
        print("\nInterrupted by user.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
