# Operations FAQ

## How do I run the writer-reviewer agent?
Use `.venv\\Scripts\\python.exe src/ifoundry/agents/writer_reviewer/agent.py "<request>"`.

## How do I run the FAQ agent?
Use `.venv\\Scripts\\python.exe src/ifoundry/agents/faq_reader/agent.py "<question>"`.

## Why might governance show approval required?
Rules marked `require_approval` are auto-rejected when no approval handler is configured, so the output is blocked pending approval.

## Where should new agents be added?
Add new agents under `src/ifoundry/agents` and shared logic under `src/ifoundry`.
