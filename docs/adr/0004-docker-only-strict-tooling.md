# 0004. Docker-only development with strict tooling

- **Status:** Accepted
- **Date:** 2026-12-28

## Context

Anyone should be able to start the project with one command, and the code should be a good example of modern
Python for a reader who is new to it.

## Decision

Python and all tools run in Docker Compose. `uv` manages dependencies, `ruff` formats and lints, `pyright`
checks types in strict mode and `pytest` runs the tests. GitHub Actions runs all of them on every PR.

## Alternatives considered

- **Python on the host** — faster to start, but depends on each machine's setup.
- **pip, black, flake8 and mypy** — more separate tools for the same job.

## Consequences

- The only requirement on the host is Docker.
- Libraries without type information need small typed wrappers.
