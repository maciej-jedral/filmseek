# Architecture decision records

An ADR records one decision that lasts: the context, what was chosen, what was rejected and why, and what
follows from it. Write one when choosing or changing a technology, a data store, a pipeline or a
project-wide convention. Decisions that matter only to one change stay in that change's spec.

## How

1. Take the next number: `NNNN-short-kebab-title.md`. Keep it to about half a page.
2. Status starts as `Proposed`; it becomes `Accepted` once the owner agrees.
3. An accepted ADR is never rewritten. To change a decision, write a new ADR and set the old one's status to
   `Superseded by [NNNN](NNNN-title.md)`.
4. Update `AGENTS.md` if the current state changed.

## Template

```markdown
# NNNN. Title in sentence case

- **Status:** Proposed | Accepted | Superseded by [NNNN](NNNN-title.md)
- **Date:** YYYY-MM-DD

## Context

## Decision

## Alternatives considered

- **Option** — why not.

## Consequences
```
