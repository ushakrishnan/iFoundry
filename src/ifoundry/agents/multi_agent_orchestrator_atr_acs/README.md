---
title: Integrated Orchestrator + ATR + ACS Sample
description: Run a full integrated flow where multi-agent orchestration output is evaluated by ATR+ACS policy checks.
ms.date: 2026-06-17
ms.topic: how-to
---

## Integrated Orchestrator + ATR + ACS Sample

This sample combines two existing iFoundry systems into one end-to-end execution path:

1. Multi-agent orchestration (`faq_reader` + `writer_reviewer`) from `multi_agent_orchestrator`
2. ATR+ACS policy gate from `atr_acs_integrated`

The integrated flow evaluates generated orchestrator output through policy checks before final acceptance.

## Workflow

```mermaid
flowchart LR
	A["User request"] --> B["Integrated sample entry<br/>agent.py: run_integrated_sample()"]
	B --> C["Orchestrator execution<br/>multi_agent_orchestrator/agent.py: orchestrate()"]

	subgraph Governance Gate
		D["Evaluate orchestrator output<br/>agt_routines.py: evaluate_orchestrator_output()"]
		E["Map to ACS context<br/>atr_acs_integrated/agt_routines.py: map_atr_to_acs_context()"]
		F["ACS community evaluation<br/>atr_acs_integrated/agt_routines.py: evaluate_community_rules()"]
		G{"Safety decision<br/>atr_acs_integrated/agt_routines.py: compose_integrated_decision()"}
	end

	C --> D --> E --> F --> G
	C --> H["Original orchestrator response<br/>multi_agent_orchestrator/agent.py: format_final_output()"]

	G -->|allow| I[Safety result: allow]
	G -->|block| J[Safety result: block]
	G -->|escalate| K[Safety result: escalate]

	I --> L["Final integrated output<br/>agent.py: run_integrated_sample()"]
	J --> L
	K --> L

	H --> L
	L --> M["Safety gate details<br/>agt_routines.py: format_safety_gate_note()<br/>reason, checks, JSON"]
```

## File Layout

- `agent.py`: integrated runtime and CLI entrypoint
- `agt_routines.py`: ATR+ACS policy-gate helper routines

## Run

```powershell
# Run with default request and tool_output event type
.\.venv\Scripts\python.exe src\ifoundry\agents\multi_agent_orchestrator_atr_acs\agent.py

# Run with custom request
.\.venv\Scripts\python.exe src\ifoundry\agents\multi_agent_orchestrator_atr_acs\agent.py "Write a release announcement for our governance toolkit"

# Run with explicit event type for policy mapping
.\.venv\Scripts\python.exe src\ifoundry\agents\multi_agent_orchestrator_atr_acs\agent.py "Summarize our features" --event-type user_prompt
```

## What You Get

The integrated result contains:

* orchestrator routing and execution output
* an ATR+ACS safety gate section
* detailed failure information when the gate blocks or escalates
* a machine-readable JSON block for troubleshooting matched rules

## Behavior

1. Orchestrator detects intent and routes request to one or more specialized agents.
2. Orchestrator output is generated with routing/governance transparency.
3. ATR annotation scans orchestrator output for threat patterns.
4. ACS community rules evaluate mapped policy context.
5. Integrated result is marked as `pass`, `block`, or `escalate`.

## Policy Inputs

- Manifest: `policy/atr_acs_integrated_manifest.yaml`
- ACS rules: `policy/atr_acs_integrated_policy.yaml`

You can override manifest path using `--manifest`.

## Notes

* The integrated gate evaluates orchestrator output using `tool_output` by default.
* You can override the event type with `--event-type` when you want to test alternate mapping behavior.
