---
title: FAQ Reader
description: Run the FAQ reader sample that retrieves local markdown FAQ files, ranks them, and answers questions from the selected context.
ms.date: 2026-06-17
ms.topic: how-to
---

## FAQ Reader

This sample answers factual questions from local markdown FAQ files stored in the sample folder.

It combines simple retrieval with an agent workflow:

* FAQ files are loaded from disk.
* The most relevant files are selected for the question.
* The selected context is passed to the FAQ workflow.
* A governance check evaluates the answer before final output.

## Workflow

```mermaid
sequenceDiagram
    actor User
    participant CLI as CLI - agent.py :: create_parser()
    participant Files as FAQ Files - agent.py :: read_faq_documents()
    participant Ranker as Retrieval Ranker - agent.py :: top-k selection
    participant Reader as FAQ Reader Agent - agent.py :: run_faq_workflow(), build_faq_agent()
    participant Finalizer as Finalizer Agent - agent.py :: build_faq_finalizer_agent()
    participant Governance as Governance Gate - agt_routines.py :: check_faq_governance()

    User->>CLI: Ask a question
    CLI->>Files: Load markdown FAQ documents
    Files-->>CLI: FAQ content
    CLI->>Ranker: Score and select top-k files
    Ranker-->>CLI: Best matching context
    CLI->>Reader: Answer from selected context
    Reader-->>CLI: Draft answer
    CLI->>Finalizer: Format final answer and sources
    Finalizer-->>CLI: Final plain-text answer
    CLI->>Governance: Evaluate answer
    Governance-->>CLI: Governance note
    CLI-->>User: Answer plus sources and governance result
```

## File Layout

* `agent.py`: CLI entrypoint, FAQ retrieval, workflow execution, fallback behavior
* `agt_routines.py`: FAQ governance runtime and policy formatting
* `faqs/`: local markdown knowledge files used as the FAQ source set

## Run

```powershell
# Run with the default question
.\.venv\Scripts\python.exe src\ifoundry\agents\faq_reader\agent.py

# Run with a custom question
.\.venv\Scripts\python.exe src\ifoundry\agents\faq_reader\agent.py "How do I run the writer-reviewer agent?"

# Override FAQ directory and retrieval depth
.\.venv\Scripts\python.exe src\ifoundry\agents\faq_reader\agent.py "How does auth work?" --faq-dir src\ifoundry\agents\faq_reader\faqs --top-k 3
```

## What You Get

The final answer is plain text and ends with a short `Sources:` line listing the FAQ files used.

## Notes

* This sample retrieves from local `.md` files only.
* If the selected FAQ context is weak, the implementation includes deterministic fallback behavior to avoid empty or low-quality answers.