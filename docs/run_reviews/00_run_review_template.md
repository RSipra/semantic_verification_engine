# Run review: <scope> (<YYYY-MM-DD>)

**Run:** `<run_id>` <br>
**Code:** `<commit>` <br>
**Decision:** <Accept · Accept after re-runs · Reject> <br>
**Reviewed:** <YYYY-MM-DD>

## Run

| | |
|-|-|
| Scope | <books, chapters, question types, batch size> |
| Model, prompts | <model; prompt ids per type> |
| Result | <status per pass; questions per pass; exit code> |
| Calls | <per pass> |
| Tokens | <per pass, input / output; cached> |
| Duration | <total; per pass> |

## Losses

| Call | Pass, type | Chapters | Lost | Cause | Status |
|-|-|-|-|-|-|
| `<call_id>` | <pass, type> | <chapters> | <records / whole call> | <cause, in words> | <confirmed · inferred · unknown> |

## Findings

1. **<Short title>.** What was seen, the evidence, and what it means.

## Decision

<Accept, accept after re-runs, or reject, and why. Which gaps are re-run and which are accepted.>

## Actions

- [ ] <Fix or re-run> — <where it is tracked: backlog item, pending design change, experiment>

## Re-runs

<!-- One section per re-run, appended later: run id, scope, result, losses, decision. -->
