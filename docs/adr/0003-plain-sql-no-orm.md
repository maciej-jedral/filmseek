# 0003. Plain SQL, no ORM

- **Status:** Accepted
- **Date:** 2026-12-28

## Context

The application has a handful of queries. The interesting ones use full-text ranking and vector distance,
and reading them is part of the point of the project.

## Decision

Queries are plain SQL through `psycopg`. Schema changes are numbered SQL files applied by a small command.

## Alternatives considered

- **SQLAlchemy with Alembic** — the usual choice for larger applications, but another big library to learn
  that hides the SQL this project is about.

## Consequences

- Each query is visible as it runs in Postgres.
- Rows are mapped to typed Python objects by hand.
