"""Configuration helpers for iFoundry agent workflows.

All runtime settings are loaded from environment variables so that local,
CI, and production behavior can be controlled without code changes.
"""

from __future__ import annotations

import os
from pathlib import Path

DEFAULT_MODEL = "gpt-4.1-mini"
DEFAULT_AUTH_MODE = "aad"
DEFAULT_POLICY_PATH = "policy/basic.yaml"
DEFAULT_FAQ_DIR = "src/ifoundry/agents/faq_reader/faqs"


def require_env(var_name: str) -> str:
    """Return a required environment variable value.

    Args:
        var_name: The environment variable key to read.

    Returns:
        The non-empty environment value.

    Raises:
        ValueError: If the variable is missing or empty.
    """
    value = os.getenv(var_name)
    if not value:
        raise ValueError(f"Missing required environment variable: {var_name}")
    return value


def get_policy_path() -> Path:
    """Resolve governance policy path from environment configuration.

    Returns:
        Policy path from ``GOVERNANCE_POLICY_PATH`` or the default path.
    """
    configured_path = os.getenv("GOVERNANCE_POLICY_PATH", DEFAULT_POLICY_PATH).strip()
    return Path(configured_path)


def get_auth_mode() -> str:
    """Read and normalize the Foundry auth mode.

    Returns:
        Lowercase auth mode, expected to be ``aad`` or ``key``.
    """
    return os.getenv("FOUNDRY_AUTH_MODE", DEFAULT_AUTH_MODE).strip().lower()


def get_model_name() -> str:
    """Read the configured model deployment name.

    Returns:
        Model deployment from environment or the default model name.
    """
    return os.getenv("AZURE_AI_MODEL_DEPLOYMENT_NAME", DEFAULT_MODEL)


def get_faq_dir() -> Path:
    """Resolve FAQ directory path from environment configuration.

    Returns:
        FAQ directory from ``FAQ_FILES_DIR`` or default location.
    """
    configured_path = os.getenv("FAQ_FILES_DIR", DEFAULT_FAQ_DIR).strip()
    return Path(configured_path)
