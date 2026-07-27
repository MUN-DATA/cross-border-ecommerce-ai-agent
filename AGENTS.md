# Repository Instructions

## Private local project context

Before planning or implementing any task, check whether
`AGENTS.private.md` exists in the repository root.

If it exists:

1. Read it completely before taking action.
2. Treat it as the latest source of truth for project direction, priorities,
   scope, and task execution rules.
3. Never add, commit, push, quote, copy, publish, or expose its contents.
4. Never include its private contents in public README files, documentation,
   logs, issues, pull requests, commit messages, or generated artifacts.
5. Do not modify it unless the user explicitly requests an update.

If older task instructions conflict with `AGENTS.private.md`, follow the
latest local private instructions.

## Repository safety

- Preserve unrelated user changes.
- Inspect existing code and tests before editing.
- Implement changes in small, verifiable steps.
- Run tests appropriate to each change.
- Never claim an unimplemented feature or an unmeasured result.
- Never expose secrets, credentials, environment variables, or private data.
- Do not run `git add`, `git commit`, `git push`, create a pull request, or
  deploy unless the user explicitly requests that action.

## Engineering direction

Build a modular, reliable, and testable AI application backend. Prefer:

- Python and FastAPI
- PostgreSQL
- extensible tool interfaces
- an Agent execution loop
- SQL and RAG tools
- validation and error recovery
- tracing and evaluation
- automated tests and Docker

Prioritize a complete working workflow over framework or infrastructure
keyword stacking.

## Task workflow

For every meaningful task:

1. Read `AGENTS.private.md` if present.
2. Inspect the relevant implementation and tests.
3. Explain briefly how the task serves the current project direction.
4. Make only scoped changes.
5. Validate the result.
6. Report changed files, tests run, remaining risks, and the most valuable
   next step.
