# Run review: <scope> (<YYYY-MM-DD>)

**Run:** `<run_id>` <br>
**Code:** `<commit>` <br>
**Replaces:** `<run_id>` ([review](<file>.md)) <!-- full re-runs only; else delete --> <br>
**Decision:** <Accept · Accept after re-runs · Reject> <br>
**Reviewed:** <YYYY-MM-DD>

## Run

| | |
|-|-|
| Scope | <books, chapters, question types, batch size> |
| Model, prompts | <model; prompt ids per type; response schema; prompt-copy transforms (from the manifest)> |
| Result | <status per pass; questions per pass; exit code> |
| Calls | <per pass> |
| Tokens | <per pass, input / output; cached> |
| Duration | <total; per pass> |

## Losses

<!-- If none: "None." plus one line on what the receipts show (failed calls, rejected, quarantine, accounting). -->

| Call | Pass, type | Chapters | Lost | Cause | Status |
|-|-|-|-|-|-|
| `<call_id>` | <pass, type> | <chapters> | <records / whole call> | <cause, in words> | <confirmed · inferred · unknown> |

## Comparison with <replaced run>

<!-- Full re-runs only; else delete. Same rows both sides, from the receipts. -->

| | `<old run_id>` | `<this run_id>` |
|-|-|-|
| Unparseable generation calls | | |
| Rejected records | | |
| Questions (per type) | | |
| Generation tokens, in / out | | |
| Duration | | |

## Coverage

<!-- Questions per chapter (or chapter pair) by type, from the output file or the call logs. Flag any chapter with 0 or far below the rest. -->

| Type | <ch> | <ch> | … |
|-|-|-|-|
| <type> | | | |

## Quality read

<!-- Sample: which chapters, how many per type. Verbatim is automatic (all records); the rest by hand on the sample. Tally per check; no book text. -->

| Type | Sampled | Quote verbatim | Quote supports answer | Question clear | Quote complete | Hint useful | Explanation sound |
|-|-|-|-|-|-|-|-|
| <type> | <n> | <n / %> | <n / n> | <n / n> | <n / n> | <n / n> | <n / n> |

## Findings

1. **<Short title>.** What was seen, the evidence, and what it means.

## Decision

<Accept, accept after re-runs, or reject, and why. Which gaps are re-run and which are accepted.>

## Actions

- [ ] <Fix or re-run> — <where it is tracked: backlog item, pending design change, experiment>

## Re-runs

<!-- One section per re-run, appended later: run id, scope, result, losses, decision. -->
