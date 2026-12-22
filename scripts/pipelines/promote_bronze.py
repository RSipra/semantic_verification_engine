"""
Project: SVE (ref implementation: Harry Potter Trivia)
Promote a reviewed run into Bronze
=====================================================================================
The step between the question generation pipeline and validation.

A run's final pass writes its questions to 08_generated/output/, where they wait
for review (docs/run_reviews/). Promotion is a person's decision requiring judgement
on the run results:
    - Are the losses acceptable? A PARTIAL run or quarantined records may be fine
      as they are, or may need re-runs first (and the re-runs promoted alongside).
    - Is the quality good enough? A quick read of the questions, hints and
      quotes.
    - What does this run replace? A full re-run supersedes an earlier run of the
      same scope; a partial re-run adds to it. Only the person knows the intent.

The reviewe records their judgement in a run review (docs/run_reviews/) md file.

This script promotes the run from output/ (staging, awaiting review) into Bronze,
where the validation pipeline picks it up. It also appends one line to
bronze/promotions.jsonl -> ledger(includes the run, its books, record
count and status, the promotion time, the reason, and the review).

Usage:
    python -m scripts.pipelines.promote_bronze <run_id> --reason "..." \\
        --review docs/run_reviews/<file>.md [--dry-run]

    --dry-run runs every check and prints the ledger entry, without moving
    anything. Exit codes: 0 promoted (or would be), 1 refused (reason on
    stderr), 2 usage error.

For the folder layout and the full policy (supersession, partial re-runs, what is
never moved): refer to data/README.md.

Design:
    - Names no pass: the final pass comes from the output file's name, and the
      run status is the worst of all the run's receipts. Adding or reordering
      passes needs no change here.
    - A light script: it defines the pipeline's file suffixes itself instead of
      importing the pipeline (Prefect, the model SDK); a drift-guard test checks
      they still match.
"""

## Setup
import argparse
from datetime import datetime, timezone
import json
import sys
from pathlib import Path

from core.telemetry import PassStatus
from scripts.pipelines.generate_questions.run_question_pipeline import SEVERITY
import notebook_support.notebook_config as nb_cfg


## Constants
LEDGER = "promotions.jsonl"
OUTPUT_DIR = nb_cfg.GENERATED_OUTPUT_DIR
RUNS_DIR = nb_cfg.RUNS_DIR
MANIFESTS_DIR = nb_cfg.MANIFESTS_DIR
BRONZE_DIR = nb_cfg.BRONZE_DIR

QUESTIONS = "questions.jsonl"   # must match generate_questions (drift-guard test)
RECEIPT = "receipt.json"
MANIFEST = "manifest.json"

## Helpers

class PromotionRefused(Exception):
    """Raised when promotion cannot proceed. Message provides reason"""
    pass

def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))

def promote(run_id: str,
                reason: str,
                review: Path,
                *,
                output_dir: Path,
                runs_dir: Path,
                manifests_dir: Path,
                bronze_dir: Path,
                now: datetime | None = None,
                dry_run: bool = False) -> dict:
    """
    Move one reviewed run's final output into Bronze and record it in the ledger.

    Promotion is a person's decision; this carries it out and blocks mistakes. It
    refuses (PromotionRefused, nothing changed) if the run is a trial, has no
    output file or more than one, is already promoted (file or ledger), has
    FAILED, has a record count that differs from its final receipt, or has no
    review file or manifest. Quality is not checked here: that is the review's job.

    Args:
        run_id: the run to promote (real runs start with "run").
        reason: one line, stored in the ledger.
        review: path to the run review that justifies the promotion.
        output_dir, runs_dir, manifests_dir, bronze_dir: the folders to use.
        now: the promotion time (default: now, UTC); passed in by tests.
        dry_run: run every check and return the entry, but move nothing.

    Returns:
        The ledger entry (action, run_id, promoted_at, books, final_pass,
        run_status, records, reason, review).

    Raises:
        PromotionRefused: a check failed; the message says which.
    """

    # 1. check the run_id starts with `run` (else a trial and fails)
    if run_id.startswith('test'):
        raise PromotionRefused(
            f"{run_id}: is a trial run and never promoted (trials stay in data/trial/)")
    if not run_id.startswith('run'):
        raise PromotionRefused(
            f"{run_id}: not a run id (real runs start with 'run', trials with 'test')")

    # 2. read run files from the ouptput folder
    files = list(output_dir.glob(f"{run_id}_*_{QUESTIONS}"))

    # 2.1  in None
    if not files:
        raise PromotionRefused(f"{run_id}: no finished output file found.")
    # 2.2 if more than one (a run is duplicated and not superceded)
    if len(files)>1:
        raise PromotionRefused(f"{run_id}: more than one output file, cannot reconcile.")
    src = files[0]

    # 3. check if the run has already been promoted
    ledger = bronze_dir / LEDGER
    target = bronze_dir / f"{run_id}.jsonl"
    in_ledger = ledger.exists() and any(
        json.loads(line).get("run_id") == run_id
        for line in ledger.read_text(encoding="utf-8").splitlines() if line.strip())
    if target.exists() or in_ledger:
        raise PromotionRefused(f"{run_id}: already promoted")

    # get the last LLM pass name:
    final_pass = src.name[len(run_id) + 1 : -len(f"_{QUESTIONS}")]

    # TODO: read the run status from a run-level receipt once the orchestrator saves one
    # (today only the per-pass receipts exist; the end-of-run summary is only logged).
    receipt_path = runs_dir / f"{run_id}_{final_pass}_{RECEIPT}"
    run_receipt = _read_json(receipt_path)

    statuses = [PassStatus(_read_json(p)["status"])
                for p in runs_dir.glob(f"{run_id}_*_{RECEIPT}")]
    run_status = max(statuses, key=SEVERITY.index)

    # 4. confirm that the run status is not `FAILED`
    if run_status == PassStatus.FAILED:
        raise PromotionRefused(f"{run_id}: Cannot promote, run status is FAILED.")

    # 5. Confirm the record count in reciept and json match
    receipt_count =run_receipt['actuals']['records_written']

    with src.open(encoding="utf-8") as f:
        records = sum(1 for line in f if line.strip())

    if receipt_count != records:
        raise PromotionRefused(f"{run_id}: record count in {src.name} ({records}) "
                               f"differs from the receipt ({receipt_count})")

    # 6. check manual review exists
    if not Path(review).is_file():
        raise PromotionRefused(f"review not found: {review}")

    # 7. check manifest exists and find books covered by run
    manifests = sorted(manifests_dir.glob(f"{run_id}_*_{MANIFEST}"))
    if not manifests:
        raise PromotionRefused(f"{run_id}: no manifest found")
    books = _read_json(manifests[0])["scope"]["target_books"]

    # timestamp
    timestamp = now if now is not None else datetime.now(timezone.utc)


    entry = {
        "action":"promote",
        "run_id": run_id,
        "run_status": run_status.value,
        "promoted_at": timestamp.isoformat(),
        "books": books,
        "final_pass": final_pass,
        "records": records,
        "reason":reason,
        "review": str(review),
    }

    if not dry_run:
        src.rename(target)
        with ledger.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")

    return entry


def main(argv: list[str] | None = None) -> int:
    """
    Command line entry point: promote one reviewed run into Bronze.

    Usage: python -m scripts.pipelines.promote_bronze <run_id> --reason "..."
           --review docs/run_reviews/<file>.md [--dry-run]

    Returns the exit code: 0 promoted (or would be, with --dry-run), 1 refused
    (reason on stderr). argparse exits with 2 on a usage error.
    """
    # 1. Setup the Argument Parser
    parser = argparse.ArgumentParser(
        description="Promote run results for Bronze-staging")  # format helper display
    # 2. Add parser arguments
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="A dry run of bronze promotion"
        )
    parser.add_argument("run_id", help="Run to promote, e.g. run20261222_ab12cd34")
    parser.add_argument("--reason", required=True,
                        help="Why this run goes into Bronze (one line, stored in the ledger)")
    parser.add_argument("--review", required=True, type=Path,
                        help="Path to the run review that justifies the promotion")

    # 3. Parse arguments
    args = parser.parse_args(argv)

    # 4. Promote run
    try:
        entry = promote(args.run_id, args.reason, args.review,
                        output_dir=OUTPUT_DIR, runs_dir=RUNS_DIR,
                        manifests_dir=MANIFESTS_DIR, bronze_dir=BRONZE_DIR,
                        dry_run=args.dry_run)
    except PromotionRefused as refusal:
        print(f"Refused: {refusal}", file=sys.stderr)
        return 1

    print(("Would promote: " if args.dry_run else "Promoted: ") + json.dumps(entry))
    return 0


if __name__ == "__main__":

    sys.exit(main())
