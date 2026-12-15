# Docs

Design records for the Semantic Verification Engine (SVE): what was decided, why, and what is still open.

| File | Holds |
|-|-|
| [00_DESIGN_DOC_AND_ARCHITECTURE.md](00_DESIGN_DOC_AND_ARCHITECTURE.md) | Architecture, constraints, phase design, pattern mapping |
| [01_EXECUTION_PLAN.md](01_EXECUTION_PLAN.md) | Sprint plan and exit criteria |
| [02_system_thinking_casestudy.md](02_system_thinking_casestudy.md) | Systems-thinking analysis behind quality and session-size targets |
| [03_engineering_backlog.md](03_engineering_backlog.md) | Open work, by area |
| [04_pending_design_changes.md](04_pending_design_changes.md) | Design changes decided in principle but not yet built |
| [adrs/](adrs/) | Architecture Decision Records (ADRs), one per decision |
| [adrs/ADR_SCOPE_MAP.md](adrs/ADR_SCOPE_MAP.md) | Which code each ADR governs (the single source for ADR scope) |
| [run_reviews/](run_reviews/) | Judgement on each real pipeline run: losses by cause, the decision, re-runs and fixes |
| [archive/](archive/) | Superseded Phase 1 material, kept for history |

> **Working trackers** (updated continuously during active development, often in the same commit as the code): execution plan, engineering backlog, pending design changes.
> **Records** (change only when a decision changes): design doc, ADRs, ADR scope map.

---

## Why the docs are this detailed

The depth is deliberate. The records serve three readers, and each needs something different.

| Reader | Uses the docs for | Needs most |
|-|-|-|
| Me, later | Recalling why a choice was made before changing it | Accuracy |
| AI assistants | Loading project context instead of re-explaining it | Accuracy, current status |
| Reviewers (hiring managers, engineers) | Judging design reasoning in a few minutes | A short way in |

- **Writing is cheap with AI support; accuracy is not.** Drafting and restructuring cost little now. Only the author can confirm a record matches what was decided and what the code does.
- **Records are working context.** A design review or a refactor plan can start from the docs rather than from memory. That only works if the docs are current.
- **Volume is affordable; drift is not.** The main cost of detailed docs is keeping them true, not writing them.

---

## Drift

**Drift** is when a record no longer matches the code or the current decision, for example an ADR describing a design that was later changed.

Drift matters more now that AI reads these docs. A human skims past a stale paragraph. An AI treats it as true and builds on it, so a stale record produces confident, wrong advice.

### Rules that prevent drift

1. **Change the record in the same commit as the code** when a change contradicts an ADR or the design doc.
2. **Never silently rewrite a decision.** Mark it `Updated (date)` with a short note, or `Superseded by ADR-…`. The history is part of the value.
3. **Separate "decided" from "built".** Accepted means the decision is made; add `Implemented (date)` once the code reflects it. An Accepted ADR without that marker is a decision the code may not yet match.
4. **Every ADR states when it was last checked**: a `Last checked against code: YYYY-MM-DD` line under the status (in the ADR template).
5. **Scope lives in the scope map, not in the ADRs.** Paths change for code reasons, so a refactor edits one file and frozen ADRs stay untouched. A new ADR gets its map row in the same commit; the map check fails until it does.
6. **New ADRs only for decisions that are non-obvious and costly to reverse.** Smaller choices go in the backlog or a one-line register entry.
7. **New ADRs compare at least three options:** the choice, its closest peer, and the simplest option (plain code or no tool). Where an option was not considered at the time, say so.

### Before and after a phase freeze

Freezing a phase freezes its decisions, not its code. Bug fixes, refactors and dependency changes continue, so drift slows after a freeze but does not stop.

| | While building (before freeze) | After freeze |
|-|-|-|
| What the ADRs record | Current thinking | How the thinking evolved |
| Changing a decision | Edit in place, with an `Updated (date)` note | New ADR that supersedes it; old ADR gets `Superseded by ADR-…` |
| Drift rate | High; rule 1 matters most | Low |
| Drift checks | At each event trigger below | Only before a release or after a refactor |

Editing a frozen ADR would erase the decision history that makes the records worth reading.

**How the next phase builds on a frozen one.** Phase 2's ADRs are the baseline Phase 3 inherits; any Phase 2 ADR that Phase 3 does not touch stays in force.

- **Phase 3 changes a Phase 2 decision** → a new `ADR-P3-…` that supersedes it; the Phase 2 ADR gets `Superseded by ADR-P3-…`.
- **Phase 3 adds something new** → a new `ADR-P3-…`, marked `Implemented (date)` once the code matches.
- **Phase 3 ADRs can still be edited in place** until Phase 3 freezes.

### Status vocabulary

| Status | Meaning |
|-|-|
| 🚧 Proposed | Under consideration; not decided |
| ✅ Accepted | Decided; the code may not match yet |
| ✅ Accepted · Implemented (date) | Decided and reflected in the code |
| ✅ Accepted (retroactive) | Recorded after the fact, for a choice already in the code |
| 🔄 Updated (date) | Still in force; details changed since first written |
| ⛔ Superseded by ADR-… | Replaced; kept for history |
| ⏳ Deferred | Decided not to do yet, with a revisit trigger |

---

## Drift check

A time-boxed, AI-assisted comparison of the records against the code. About 1 hour.

### When to run one

Checks are triggered by events, not the calendar: event-triggered reviews are the ones that keep happening.

- Before a milestone: a book run, a deploy, a README or portfolio pass
- After a refactor that touches modules an ADR describes
- When freezing a phase: one full check, so the frozen records start accurate

### Steps

1. **Pick the scope.** Run `python scripts/dev/adr_drift_scope.py <last-check-commit>` from the repo root. It lists the ADRs touched by every file changed since that commit, changed files the [ADR scope map](adrs/ADR_SCOPE_MAP.md) does not cover, and any map problems. Add any ADR whose "last checked" date is oldest.
2. **Load the context.** Give the assistant read access to the repo, the ADRs in scope, and the relevant design-doc sections.
3. **Compare.** For each record, ask: does the code do what the record says? Does each "options considered" list include the closest peer?
4. **Record findings** in one table: where · what the record says · what the code does · fix.
5. **Fix or schedule.** Status lines and small corrections now; larger rewrites go to the backlog.
6. **Update the "last checked" dates** on every record reviewed.

### Output

A findings table, either appended to the log below or kept as a separate review doc that the log links to.

### Between checks

| When | Do |
|-|-|
| Before committing a code change | `python scripts/dev/adr_drift_scope.py`; if a listed ADR no longer matches, update it in the same commit |
| Adding an ADR | Add its row to the scope map in the same commit |
| Moving or renaming a module | `python scripts/dev/adr_drift_scope.py --check` reports the stale paths; fix the map rows in the same commit |
| Adding a module | The run lists it as not covered; add it to an ADR's row or to "Paths with no ADR" |

---

## Drift check log

| Date | Scope | Findings | Record |
|-|-|-|-|
| 2026-12-08 | Tool choices and the generation pipeline (commit `f69c64a`) | ADR-P2-023 describes derived per-pass API schemas that the code no longer uses; `json_response_schema` is configured but never sent; structured-output choice undocumented; ADR-P2-020 to P2-024 missing from the design-doc table; heading typos in ADR-P1-004 and ADR-P2-019. Scope-map pass added: ADR-P1-003 cites the old `src/ds_utils/` path; ADR-P2-008 is only partly built (no JSON formatter, runtime logging disabled); ADR-P2-021 names `gold_master_id` and a removed publisher pipeline. Accepted but not yet built: ADR-P2-006, P2-007, P2-017 (leave without an `Implemented` marker) | Design Choices Review (Dec 2026); [ADR scope map](adrs/ADR_SCOPE_MAP.md) |
