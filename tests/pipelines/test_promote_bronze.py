"""
Tests for scripts/pipelines/promote_bronze.py: moving a reviewed run into Bronze.

Promotion is a person's decision; the script carries it out and blocks mistakes
(a trial run, a second promotion, a failed run, missing records, a wrong review
path). Each test builds a small invented run in tmp_path: the final pass's
questions file in output/, its receipt (and optionally earlier passes' receipts)
in runs/, the generation manifest in manifests/, and a review file. Nothing
touches the real data tree.

Every refusal must leave everything as it was: the file stays in output/ and the
ledger is unchanged.
"""
# pylint: disable=missing-function-docstring   # test names describe the check
import json
from datetime import datetime, timezone
from types import SimpleNamespace as NS

import pytest

import scripts.pipelines.promote_bronze as pr

RUN = "run20261220_abcd1234"
FINAL = "semantic_enrichment"
NOW = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def run_env(tmp_path):
    """
    Invented run folders. Returns a namespace with:
      make_run(...): write one run's output file, receipt and manifest
      promote(...):  call pr.promote with the fake folders
      ledger():      the ledger's entries ([] if it doesn't exist)
      output_file(): the run's file in output/
    """
    dirs = NS(**{name: tmp_path / name for name in ("output", "runs", "manifests", "bronze")})
    for d in vars(dirs).values():
        d.mkdir()
    review = tmp_path / "review.md"
    review.write_text("# Invented review\n", encoding="utf-8")

    def output_file(run_id=RUN):
        return dirs.output / f"{run_id}_{FINAL}_questions.jsonl"

    def make_run(run_id=RUN, records=3, status="SUCCESS", receipt_records=None,
                 manifest=True, earlier=()):
        """earlier: (pass name, status) pairs for receipts of passes before the final one."""
        output_file(run_id).write_text(
            "".join(json.dumps({"syn_id": f"{run_id}_{i}"}) + "\n" for i in range(records)),
            encoding="utf-8")
        written = records if receipt_records is None else receipt_records
        (dirs.runs / f"{run_id}_{FINAL}_receipt.json").write_text(json.dumps(
            {"run_id": run_id, "llm_pass": FINAL, "status": status,
             "actuals": {"records_written": written}}), encoding="utf-8")
        for llm_pass, pass_status in earlier:
            (dirs.runs / f"{run_id}_{llm_pass}_receipt.json").write_text(json.dumps(
                {"run_id": run_id, "llm_pass": llm_pass, "status": pass_status,
                 "actuals": {"records_written": records}}), encoding="utf-8")
        if manifest:
            (dirs.manifests / f"{run_id}_generation_manifest.json").write_text(
                json.dumps({"scope": {"target_books": ["BOOK_X"]}}), encoding="utf-8")

    def promote(run_id=RUN, review_path=review, dry_run=False):
        return pr.promote(run_id, "invented reason", review_path,
                          output_dir=dirs.output, runs_dir=dirs.runs,
                          manifests_dir=dirs.manifests, bronze_dir=dirs.bronze,
                          now=NOW, dry_run=dry_run)

    def ledger():
        path = dirs.bronze / pr.LEDGER
        if not path.exists():
            return []
        return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]

    return NS(dirs=dirs, review=review, make_run=make_run, promote=promote,
              ledger=ledger, output_file=output_file)


# =====================================================================================
# Promotion: the file moves into Bronze and the ledger records why
# =====================================================================================
def test_promote_moves_the_file_and_records_it(run_env):
    run_env.make_run()
    entry = run_env.promote()

    bronze_file = run_env.dirs.bronze / f"{RUN}.jsonl"
    assert bronze_file.exists()
    assert not run_env.output_file().exists()                  # moved, not copied
    assert len(bronze_file.read_text(encoding="utf-8").splitlines()) == 3
    assert entry == {
        "action": "promote",
        "run_id": RUN,
        "promoted_at": NOW.isoformat(),
        "books": ["BOOK_X"],
        "final_pass": FINAL,
        "run_status": "SUCCESS",
        "records": 3,
        "reason": "invented reason",
        "review": str(run_env.review),
    }
    assert run_env.ledger() == [entry]


def test_ledger_appends_one_line_per_promotion(run_env):
    other = "run20261221_ef567890"
    run_env.make_run()
    run_env.make_run(run_id=other)
    run_env.promote()
    run_env.promote(run_id=other)
    assert [e["run_id"] for e in run_env.ledger()] == [RUN, other]


def test_dry_run_checks_but_changes_nothing(run_env):
    run_env.make_run()
    entry = run_env.promote(dry_run=True)
    assert entry["run_id"] == RUN                              # what would be recorded
    assert run_env.output_file().exists()
    assert not (run_env.dirs.bronze / f"{RUN}.jsonl").exists()
    assert run_env.ledger() == []


# =====================================================================================
# Refusals: each mistake is blocked, and nothing changes
# =====================================================================================
def test_refuses_a_trial_run(run_env):
    trial = "test20261220_abcd1234"
    run_env.make_run(run_id=trial)
    with pytest.raises(pr.PromotionRefused, match="trial run"):
        run_env.promote(run_id=trial)
    assert run_env.output_file(trial).exists()
    assert run_env.ledger() == []


def test_refuses_a_run_with_no_finished_output(run_env):
    with pytest.raises(pr.PromotionRefused, match="no finished output"):
        run_env.promote()


def test_refuses_a_run_with_more_than_one_output_file(run_env):
    run_env.make_run()
    (run_env.dirs.output / f"{RUN}_other_pass_questions.jsonl").write_text("{}\n", encoding="utf-8")
    with pytest.raises(pr.PromotionRefused, match="more than one output file"):
        run_env.promote()
    assert run_env.output_file().exists()


def test_refuses_a_run_already_in_bronze(run_env):
    run_env.make_run()
    (run_env.dirs.bronze / f"{RUN}.jsonl").write_text("{}\n", encoding="utf-8")
    with pytest.raises(pr.PromotionRefused, match="already promoted"):
        run_env.promote()
    assert run_env.output_file().exists()


def test_refuses_a_run_already_in_the_ledger(run_env):
    """A crash after the move but before the ledger line, or a hand-edited ledger:
    the ledger alone is enough to refuse."""
    run_env.make_run()
    (run_env.dirs.bronze / pr.LEDGER).write_text(
        json.dumps({"action": "promote", "run_id": RUN}) + "\n", encoding="utf-8")
    with pytest.raises(pr.PromotionRefused, match="already promoted"):
        run_env.promote()
    assert run_env.output_file().exists()
    assert len(run_env.ledger()) == 1                          # unchanged


def test_refuses_a_failed_final_pass(run_env):
    run_env.make_run(status="FAILED")
    with pytest.raises(pr.PromotionRefused, match="FAILED"):
        run_env.promote()
    assert run_env.output_file().exists()


def test_refuses_when_record_count_differs_from_the_receipt(run_env):
    run_env.make_run(records=3, receipt_records=4)             # a record is missing
    with pytest.raises(pr.PromotionRefused, match="record count"):
        run_env.promote()
    assert run_env.output_file().exists()


def test_refuses_a_missing_review(run_env, tmp_path):
    run_env.make_run()
    with pytest.raises(pr.PromotionRefused, match="review not found"):
        run_env.promote(review_path=tmp_path / "no_such_review.md")
    assert run_env.output_file().exists()


def test_refuses_a_run_without_a_manifest(run_env):
    run_env.make_run(manifest=False)
    with pytest.raises(pr.PromotionRefused, match="no manifest"):
        run_env.promote()
    assert run_env.output_file().exists()


@pytest.mark.parametrize(
    "earlier, final, expected",
    [
        ([("generation", "SUCCESS"), ("lex_enrichment", "SUCCESS")], "SUCCESS", "SUCCESS"),
        ([("generation", "PARTIAL"), ("lex_enrichment", "SUCCESS")], "SUCCESS", "PARTIAL"),
        ([("generation", "SUCCESS"), ("lex_enrichment", "SUCCESS")], "PARTIAL", "PARTIAL"),
    ],
    ids=["all_success", "earlier_pass_partial", "final_pass_partial"],
)
def test_ledger_records_the_worst_status_of_all_passes(run_env, earlier, final, expected):
    """The final pass can succeed on what it received while an earlier pass lost
    questions: the ledger records the run's status (the worst of its passes)."""
    run_env.make_run(status=final, earlier=earlier)
    assert run_env.promote()["run_status"] == expected


def test_partial_final_pass_can_be_promoted(run_env):
    """PARTIAL means some questions were lost, not that the run failed; the review
    decides whether a partial run is accepted."""
    run_env.make_run(status="PARTIAL")
    assert run_env.promote()["run_id"] == RUN


def test_file_suffixes_match_the_pipeline():
    """promote_run defines the pipeline's file suffixes itself (to stay a light
    script); this guard fails if the pipeline renames one."""
    import scripts.pipelines.generate_questions.generate_questions as gen  # pylint: disable=import-outside-toplevel
    assert (pr.QUESTIONS, pr.RECEIPT, pr.MANIFEST) == (gen.QUESTIONS, gen.RECEIPT, gen.MANIFEST)


# =====================================================================================
# main(): command line in, exit code out
# =====================================================================================
@pytest.fixture
def cli(run_env, monkeypatch):
    """run_env with the module's folder constants pointed at the fake folders."""
    monkeypatch.setattr(pr, "OUTPUT_DIR", run_env.dirs.output)
    monkeypatch.setattr(pr, "RUNS_DIR", run_env.dirs.runs)
    monkeypatch.setattr(pr, "MANIFESTS_DIR", run_env.dirs.manifests)
    monkeypatch.setattr(pr, "BRONZE_DIR", run_env.dirs.bronze)
    return run_env


def test_main_promotes_and_exits_0(cli):
    cli.make_run()
    code = pr.main([RUN, "--reason", "invented reason", "--review", str(cli.review)])
    assert code == 0
    assert (cli.dirs.bronze / f"{RUN}.jsonl").exists()


def test_main_dry_run_exits_0_and_changes_nothing(cli):
    cli.make_run()
    code = pr.main([RUN, "--reason", "r", "--review", str(cli.review), "--dry-run"])
    assert code == 0
    assert cli.output_file().exists()
    assert cli.ledger() == []


def test_main_refusal_exits_1_and_says_why(cli, capsys):
    cli.make_run(status="FAILED")
    code = pr.main([RUN, "--reason", "r", "--review", str(cli.review)])
    assert code == 1
    assert "FAILED" in capsys.readouterr().err
    assert cli.output_file().exists()


@pytest.mark.parametrize("args", [[RUN], [RUN, "--reason", "r"], [RUN, "--review", "x.md"]],
                         ids=["neither", "no_review", "no_reason"])
def test_main_requires_reason_and_review(cli, args):
    with pytest.raises(SystemExit) as exc:
        pr.main(args)
    assert exc.value.code == 2                                 # argparse usage error
