---
title: Writer Reviewer Collaboration
description: Run the writer-reviewer sample that drafts content, reviews it, and applies a governance gate before returning the final result.
ms.date: 2026-06-17
ms.topic: how-to
---

## Writer Reviewer Collaboration

This sample shows a two-agent content workflow:

* A writer creates an initial draft from the user request.
* A reviewer returns concise feedback.
* The writer refines the draft.
* A governance check evaluates the final content before output.

## Workflow

```mermaid
sequenceDiagram
    actor User
    participant CLI as CLI - agent.py :: create_parser(), run_collaboration()
    participant Writer as Writer Agent - agent.py :: build_writer_agent()
    participant Reviewer as Reviewer Agent - agent.py :: build_reviewer_agent()
    participant Governance as Governance Gate - agt_routines.py :: check_content_governance()

    User->>CLI: Content request
    CLI->>Writer: Create initial draft
    Writer-->>CLI: Draft content
    CLI->>Reviewer: Review draft
    Reviewer-->>CLI: Feedback bullets
    CLI->>Writer: Refine using feedback
    Writer-->>CLI: Refined content
    CLI->>Governance: Evaluate refined content
    Governance-->>CLI: Approval status and note
    CLI-->>User: Final content plus governance result
```

## File Layout

* `agent.py`: CLI entrypoint, Foundry client setup, workflow execution
* `agt_routines.py`: governance runtime, policy evaluation, approval formatting

## Run

```powershell
# Run with the default request
.\.venv\Scripts\python.exe src\ifoundry\agents\writer_reviewer\agent.py

# Run with a custom request
.\.venv\Scripts\python.exe src\ifoundry\agents\writer_reviewer\agent.py "Write a product launch email for a new analytics dashboard."
```

## What You Get

The sample returns:

* reviewer feedback generated during the workflow
* refined final content from the writer
* a governance note describing whether the content passed policy evaluation

## Notes

* `--server` exists as a debugging placeholder for local agentdev tasks.
* Governance behavior is implemented in `agt_routines.py`, not in the workflow chain itself.