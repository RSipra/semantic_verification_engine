# Run reviews

A run review is a person's judgement on a real pipeline run: what failed and why, whether
the output is accepted, and which re-runs or fixes follow. The receipts record the facts;
the review records the decision and the reasoning behind it.

## Why it is manual

Deciding whether a run's output may enter Bronze is a judgement call today: which losses are
acceptable, whether a failure is random or systematic, whether a gap is worth a re-run. The
pipeline reports; a person decides. The review is where that decision is written down, so it
can be checked later and compared across runs.

## When to write one

- After every **real run** (`run` prefix), before its output is promoted to Bronze.
- **One review per book run and its re-runs.** Re-runs exist to fill the book run's gaps, so
  they are appended to its review as sections, not given files of their own. A **full re-run**
  that replaces a book run is a new book run: it gets its own review, which compares it with
  the run it replaces.
- **Not for trial runs** (`test` prefix). Trials feed experiments (the experiments log), not
  the dataset.

## How it relates to the other records

| Record | Holds | Written by |
|-|-|-|
| Manifest, call log, receipt (`data/07_pipeline_logs/`) | What the run did: calls, tokens, losses by cause | The pipeline |
| Quarantine file (local only) | Each loss with its raw response | The pipeline |
| **Run review** (here) | What the losses mean, the decision, the follow-up | A person |
| `bronze/promotions.jsonl` | That the decision was carried out; each line names its review | `scripts/pipelines/promote_bronze.py` |
| Engineering backlog | The follow-up work | A person |

## After the review: promote

Once the review accepts a run, promote it into Bronze (folder layout and policy:
[data/README.md](../../data/README.md)):

```bash
# 1. check first: runs every check, prints the ledger line, moves nothing
python -m scripts.pipelines.promote_bronze <run_id> --dry-run \
  --reason "one line: why this run goes in" --review docs/run_reviews/<file>.md
# 2. promote (same command without --dry-run)
python -m scripts.pipelines.promote_bronze <run_id> \
  --reason "one line: why this run goes in" --review docs/run_reviews/<file>.md
# 3. version the dataset (dvc push before git push)
dvc add data/08_generated && git add data/08_generated.dvc
```

A refusal (exit 1) changes nothing and says why. If the run replaces an earlier promoted
run, move the old one to `superseded/` and record it in the ledger by hand (see the policy).

## Rules

- **No book text.** Describe failures in your own words or with invented examples; raw
  responses stay in the local quarantine files.
- **Separate what is confirmed from what is inferred.** A cause is *confirmed* when the
  evidence shows it, *inferred* when it is likely but the evidence is missing, *unknown*
  otherwise.
- **The review records the run as it ran.** Fixes go in later commits that point back to
  the finding they address.
- File name: `YYYY-MM-DD_<scope>.md` (the book run's date), from
  [00_run_review_template.md](00_run_review_template.md).
