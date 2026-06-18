#!/usr/bin/env python3
# Copyright (c) Microsoft Corporation.
# SPDX-License-Identifier: MIT

"""Test script to validate governance policy rules."""

from __future__ import annotations

import sys
from pathlib import Path

# Add src to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from ifoundry.governance.manager import (
    GovernanceManager,
    ActionDecision,
)


def test_policy_rules() -> None:
    """Run policy validation tests."""
    governance = GovernanceManager(Path(__file__).parent.parent / "policy" / "basic.yaml")
    
    test_cases = [
        # (action, params, expected_decision, description)
        (
            "drop",
            {"table": "users"},
            ActionDecision.DENY,
            "Block destructive DROP operation",
        ),
        (
            "delete",
            {"table": "records"},
            ActionDecision.DENY,
            "Block destructive DELETE operation",
        ),
        (
            "send_email",
            {"recipient": "user@example.com", "subject": "Launch"},
            ActionDecision.REQUIRE_APPROVAL,
            "Require approval for email sending",
        ),
        (
            "select",
            {"table": "users"},
            ActionDecision.ALLOW,
            "Allow read-only SELECT operation",
        ),
        (
            "api_call",
            {"endpoint": "/users"},
            ActionDecision.ALLOW,
            "Allow normal API calls",
        ),
        (
            "database_connect",
            {"host": "localhost"},
            ActionDecision.REQUIRE_APPROVAL,
            "Require approval for database connections",
        ),
        (
            "external_api_call",
            {"service": "payment-gateway"},
            ActionDecision.REQUIRE_APPROVAL,
            "Require approval for external service calls",
        ),
    ]
    
    passed = 0
    failed = 0
    
    print("=" * 80)
    print("GOVERNANCE POLICY TEST SUITE")
    print("=" * 80)
    print()
    
    for action, params, expected, description in test_cases:
        decision = governance.evaluate_action(action, params)
        status = "PASS" if decision.decision == expected else "FAIL"
        
        if decision.decision == expected:
            passed += 1
        else:
            failed += 1
        
        print(f"[{status}] {description}")
        print(f"       Action: {action}, params: {params}")
        print(f"       Expected: {expected.value}, Got: {decision.decision.value}")
        if decision.rule_name:
            print(f"       Rule: {decision.rule_name}")
        if decision.reason:
            print(f"       Reason: {decision.reason}")
        if decision.approvers:
            print(f"       Approvers: {', '.join(decision.approvers)}")
        print()
    
    print("=" * 80)
    print(f"RESULTS: {passed} passed, {failed} failed ({passed + failed} total)")
    print("=" * 80)
    
    return failed == 0


if __name__ == "__main__":
    try:
        success = test_policy_rules()
        sys.exit(0 if success else 1)
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)
