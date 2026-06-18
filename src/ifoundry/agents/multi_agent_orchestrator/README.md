---
title: Multi Agent Orchestrator
description: Run the multi-agent orchestrator sample that detects user intent, routes work to specialized agents, and applies orchestration governance.
ms.date: 2026-06-17
ms.topic: how-to
---

## Multi Agent Orchestrator

This sample acts as an agent mesh coordinator across the repository examples.

It decides whether a request should go to:

* the FAQ reader for factual questions
* the writer-reviewer workflow for content generation
* both in sequence for collaborative requests that require research plus writing

## Workflow

```mermaid
flowchart TD
    A["User request"] --> B["Detect intent<br/>agent.py: detect_intent_from_request()"]
    B --> C["Routing governance<br/>agt_routines.py: check_routing_governance()"]
    C --> D["Control tower check<br/>agt_routines.py: check_control_tower_collective()"]
    D --> E{"Route selection<br/>agent.py: orchestrate()"}

    subgraph Specialized execution
        F["FAQ reader path<br/>agent.py: execute FAQ route"]
        G["Writer-reviewer path<br/>agent.py: execute content route"]
        H["Collaborative path<br/>agent.py: FAQ then writer-reviewer"]
    end

    E -->|Question| F
    E -->|Content generation| G
    E -->|Research plus writing| H

    F --> I["Compose orchestrator response<br/>agent.py: format_final_output()"]
    G --> I
    H --> I

    I --> J["Check collaboration governance<br/>agt_routines.py: check_collaboration_governance()"]
    J --> K["Final output<br/>agent.py: OrchestratorResult"]

    K --> L["Routing rationale"]
    K --> M["Agent results"]
    K --> N["Governance note"]
```

## File Layout

* `agent.py`: intent detection, routing, agent execution, final output formatting
* `agt_routines.py`: routing governance, collaboration governance, control tower checks

## Run

```powershell
# Run with the default collaborative request
.\.venv\Scripts\python.exe src\ifoundry\agents\multi_agent_orchestrator\agent.py

# Route to the FAQ path
.\.venv\Scripts\python.exe src\ifoundry\agents\multi_agent_orchestrator\agent.py "How do I run the writer-reviewer agent?"

# Route to the writer-reviewer path
.\.venv\Scripts\python.exe src\ifoundry\agents\multi_agent_orchestrator\agent.py "Write a launch announcement for our analytics dashboard."

# Route to the collaborative path
.\.venv\Scripts\python.exe src\ifoundry\agents\multi_agent_orchestrator\agent.py "Write an email, but first research what features to highlight."
```

## What You Get

The orchestrator returns:

* the routing decision and rationale
* outputs from the selected specialized agent path or paths
* governance notes describing whether routing and collaboration were allowed

## Notes

* `--server` exists as a debugging placeholder for local agentdev tasks.
* Governance logic is isolated in `agt_routines.py` so the orchestrator logic stays readable.