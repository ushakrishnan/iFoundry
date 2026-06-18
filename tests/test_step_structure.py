#!/usr/bin/env python3
# Copyright (c) Microsoft Corporation.
# SPDX-License-Identifier: MIT

"""Tests for numbered-step workflow structure across agent samples."""

from __future__ import annotations

import asyncio
import logging
import sys
from pathlib import Path
from types import SimpleNamespace

# Add src to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from ifoundry.agents.common.step_logging import step_logged
from ifoundry.agents.faq_reader import agent as faq_agent_module
from ifoundry.agents.multi_agent_orchestrator import agent as orchestrator_module
from ifoundry.agents.writer_reviewer import agent as writer_agent_module

test_logger = logging.getLogger("test_step_logger")


def _assert_ordered_steps(messages: list[str], expected_steps: list[str]) -> None:
    """Assert that expected step markers appear in ascending order."""
    indexes = []
    for step in expected_steps:
        indexes.append(next(i for i, value in enumerate(messages) if step in value))

    assert indexes == sorted(indexes)


def test_given_step_logged_decorator_when_applied_then_logs_step(caplog) -> None:
    # Arrange
    @step_logged(1, "Decorator test step", logger_attr="test_logger")
    def decorated_function() -> str:
        return "ok"

    # Act
    with caplog.at_level(logging.INFO):
        result = decorated_function()

    # Assert
    assert result == "ok"
    assert any("STEP 1: Decorator test step" in message for message in caplog.messages)


def test_given_faq_workflow_when_answering_then_logs_steps_in_order(monkeypatch, caplog) -> None:
    # Arrange
    sample_doc = faq_agent_module.FaqDocument(
        path=Path("operations.md"),
        title="Operations",
        content="## Runtime requirements\nUse Python 3.11",
    )

    monkeypatch.setattr(faq_agent_module, "read_faq_documents", lambda _: [sample_doc])
    monkeypatch.setattr(faq_agent_module, "select_relevant_docs", lambda *_: [sample_doc])
    monkeypatch.setattr(faq_agent_module, "build_context_block", lambda _: "context")

    async def fake_run_faq_workflow(*_args, **_kwargs) -> str:
        return "Use Python 3.11\n\nSources: operations.md"

    monkeypatch.setattr(faq_agent_module, "run_faq_workflow", fake_run_faq_workflow)
    monkeypatch.setattr(faq_agent_module, "is_weak_model_answer", lambda _answer: False)
    monkeypatch.setattr(
        faq_agent_module,
        "check_faq_governance",
        lambda *_args, **_kwargs: SimpleNamespace(approved=True, reason=None, approvers=None),
    )
    monkeypatch.setattr(
        faq_agent_module,
        "format_governance_note",
        lambda _result: "\n\n[GOVERNANCE: FAQ policy approved]",
    )

    # Act
    with caplog.at_level(logging.INFO):
        result = asyncio.run(
            faq_agent_module.answer_question(
                "What are runtime requirements?",
                Path("unused"),
                1,
                object(),
            )
        )

    # Assert
    assert "GOVERNANCE: FAQ policy approved" in result
    _assert_ordered_steps(
        caplog.messages,
        [
            "STEP 1: Loading and selecting relevant FAQ documents",
            "STEP 2: Building context block from selected documents",
            "STEP 3: Running FAQ generation workflow",
            "STEP 4: Applying quality guardrail",
            "STEP 5: Evaluating against governance policy",
        ],
    )


def test_given_writer_workflow_when_running_then_logs_steps_in_order(monkeypatch, caplog) -> None:
    # Arrange
    class FakeResult:
        def get_outputs(self) -> list[str]:
            return ["Feedback bullets", "Final refined content"]

    class FakeWorkflow:
        async def run(self, _prompt: str) -> FakeResult:
            return FakeResult()

    class FakeWorkflowBuilder:
        def __init__(self, *args, **kwargs):
            pass

        def add_chain(self, _executors):
            return self

        def build(self) -> FakeWorkflow:
            return FakeWorkflow()

    monkeypatch.setattr(writer_agent_module, "AgentExecutor", lambda *_args, **_kwargs: object())
    monkeypatch.setattr(writer_agent_module, "WorkflowBuilder", FakeWorkflowBuilder)
    monkeypatch.setattr(
        writer_agent_module,
        "check_content_governance",
        lambda *_args, **_kwargs: SimpleNamespace(approved=True, reason=None, approvers=None),
    )

    # Act
    with caplog.at_level(logging.INFO):
        result = asyncio.run(writer_agent_module.run_collaboration("Draft text", object()))

    # Assert
    assert result.refined_content == "Final refined content"
    _assert_ordered_steps(
        caplog.messages,
        [
            "STEP 1: Building workflow executors",
            "STEP 2: Executing workflow pipeline",
            "STEP 3: Evaluating content against governance policy",
        ],
    )


def test_given_orchestrator_when_running_then_logs_steps_in_order(monkeypatch, caplog) -> None:
    # Arrange
    intent = orchestrator_module.IntentDetection(
        intent="collaborative",
        confidence=0.9,
        target_agents=["faq_reader", "writer_reviewer"],
        rationale="needs both",
    )

    monkeypatch.setattr(orchestrator_module, "detect_intent_from_request", lambda _request: intent)
    monkeypatch.setattr(
        orchestrator_module,
        "check_routing_governance",
        lambda *_args, **_kwargs: SimpleNamespace(approved=True, reason=None, approvers=None),
    )
    monkeypatch.setattr(
        orchestrator_module,
        "check_control_tower_collective",
        lambda *_args, **_kwargs: SimpleNamespace(approved=True, reason=None, approvers=None),
    )
    monkeypatch.setattr(
        orchestrator_module,
        "get_control_tower_window_stats",
        lambda *_args, **_kwargs: {"total_actions": 1, "unique_agents": 1},
    )

    async def fake_faq(*_args, **_kwargs):
        return orchestrator_module.AgentCallResult("faq_reader", True, "faq answer")

    async def fake_writer(*_args, **_kwargs):
        return orchestrator_module.AgentCallResult("writer_reviewer", True, "writer answer")

    monkeypatch.setattr(orchestrator_module, "call_faq_agent", fake_faq)
    monkeypatch.setattr(orchestrator_module, "call_writer_reviewer_agents", fake_writer)
    monkeypatch.setattr(
        orchestrator_module,
        "check_collaboration_governance",
        lambda *_args, **_kwargs: SimpleNamespace(approved=True, reason=None, approvers=None),
    )

    # Act
    with caplog.at_level(logging.INFO):
        result = asyncio.run(orchestrator_module.orchestrate("do all", object()))

    # Assert
    assert result.governance_approved is True
    _assert_ordered_steps(
        caplog.messages,
        [
            "STEP 1: Detecting intent from request",
            "STEP 2: Validating routing via governance",
            "STEP 3: Validating Control Tower collective constraints",
            "STEP 4: Executing target agents",
            "STEP 5: Validating collaboration via governance",
            "STEP 6: Aggregating and returning results",
        ],
    )
