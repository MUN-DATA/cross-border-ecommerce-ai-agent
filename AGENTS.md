# Repository collaboration guidelines

## Context and engineering boundaries

Read this file, then `AGENTS.private.md` and the local project plan `docs/AI_AGENT_PROJECT_PLAN.zh-CN.md` when present. Use README, technical contracts, implementation, tests, and versioned evaluation reports as the public sources of truth.

- Keep the core Agent Runtime / Harness independent of domain tools.
- Preserve the default controlled SQL and standard RAG paths. Agentic RAG and Safe Text-to-SQL are explicit optional modes.
- Use Python, FastAPI, Pydantic, PostgreSQL, SQLAlchemy, and the existing tool and provider interfaces. Add dependencies only for demonstrated needs.
- Keep business claims within the synthetic e-commerce operations scenario. Cross-border business dimensions are outside the current verified scope.

## Development and verification

- Inspect existing code and tests before changes. Preserve unrelated working-tree modifications.
- Maintain explicit tool contracts, bounded execution, observed-evidence validation, and durable traces.
- Keep SQL candidate generation separate from database execution. Preserve AST validation, dedicated read-only roles, and resource limits.
- Preserve historical evaluation inputs, reports and hashes. Keep Golden truth outside generation context. Record changes to frozen evaluation configuration and retain first-run failures.
- Report measured results and verification scope accurately. Distinguish implementation, unit tests, integration tests, and real-model evaluation.
- Run relevant normal and failure-path tests. Update public technical documentation when behavior changes.

## Repository and data safety

- Keep credentials, `.env`, private collaboration files and personal notes local. Never publish real customer or company data.
- Require current explicit user authorization before paid model runs, Git staging, commits, pushes, pull requests, deployment or history rewriting.
- Use read-only Git inspection by default. Avoid destructive recovery operations.
- Keep private project and learning material local; follow the private instructions when available.
