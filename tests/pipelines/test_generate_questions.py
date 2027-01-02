"""
Tests for scripts/pipelines/generate_questions/generate_questions.py.

- get_chapters: reads the given folder, filters by chapter number
- process_and_save_response: lineage stamping (ADR-P2-027)
- the flow: happy path and every failure branch, with the API faked
- run-level helpers: resolve_run_dirs (trial creates, real checks), add_generation_args,
  run_cli (exit code for each way main can end)

Flow tests run the REAL `generation_pass` with the outside world replaced:
invented chapter files in tmp_path, preflight returning a result for those files (preflight
has its own tests), no API key, no token counting, no pacing sleeps, and make_api_call
returning a crafted response. All artifacts go to tmp_path.

Replaces scratch_test_generation_branches.py (scenarios 1-9).
"""
# pylint: disable=missing-function-docstring   # test names describe the check
import argparse
import json
import logging
import re
import time as _real_time
from types import SimpleNamespace as NS

import pytest

from core.constants import Book
from core.telemetry import FailureMode, PassStatus
import scripts.pipelines.generate_questions.generate_questions as gen
from scripts.corpus.preflight import PreflightResult

SHA = "a" * 64
CORPUS_ID = "0123456789abcdef"

def make_question(n: int = 1) -> dict:
    """One parsed LLM question (LLM fields only), invented text: no corpus text in tests."""
    return {
        "question_type": "FR",
        "question": f"What colour is invented test door {n}?",
        "answer": "Blue",
        "mcq_options": None,
        "llm_predicted_category": "Character Detail",
        "llm_predicted_difficulty": "Medium",
        "source_reference": "Prisoner Of Azkaban Chapter 01",
        "source_quote": f"Invented test door {n} was painted blue.",
    }


BAD = {"question": "x"}       # parses as a record, fails DTO construction

# =====================================================================================
# get_chapters
# =====================================================================================
def test_get_chapters_reads_the_given_folder(tmp_path):
    for n in (1, 2, 12):
        (tmp_path / f"prisoner_of_azkaban_chapter_{n:02d}.txt").write_text("x")
    paths = gen.get_chapters.fn([Book.BOOK_3], target_book_folder=tmp_path, chapter_filter=[1, 12])
    assert [p.name for p in paths] == ["prisoner_of_azkaban_chapter_01.txt",
                                       "prisoner_of_azkaban_chapter_12.txt"]


# =====================================================================================
# process_and_save_response: lineage stamping (ADR-P2-027).
# =====================================================================================
FILE = "book_chapter_01.txt"

def make_metadata(chapter_sha256: dict) -> dict:
    """Batch metadata with only the keys process_and_save_response reads."""
    return {
        "corpus_id": CORPUS_ID,
        "source_chapter_sha256": chapter_sha256,
        "model_name": "test-model",
        "timestamp": "2026-11-27T12:00:00+00:00",
        "prompt_id": "fr_master_prompt_test.txt",
        "generation_strategy_version": "generation_strategy_test",
        "question_type": "FR",
        "identifiers": {"pipeline_name": "pipe_q_gen_test"},
    }


def run_process(tmp_path, chapter_sha256: dict):
    """Call process_and_save_response with one invented question; return its outputs and the file"""
    out = tmp_path / "q.jsonl"
    drafts, quarantine, generated = gen.process_and_save_response(
        run_id="run",
        batch_id="batch",
        call_id="call",
        llm_pass="generation",
        parsed_response=[make_question()],
        output_file=out,
        full_metadata=make_metadata(chapter_sha256),
        finish_reason="STOP",
        logger=logging.getLogger("test")
    )
    return drafts, quarantine, generated, out


def test_lineage_stamped_on_dto_and_file(tmp_path):
    drafts, quarantine, generated, out = run_process(tmp_path, {FILE: SHA})

    assert generated == 1
    assert quarantine == []
    assert len(drafts) == 1
    assert drafts[0].corpus_id == CORPUS_ID
    assert drafts[0].source_chapter_sha256 == {FILE: SHA}

    record = json.loads(out.read_text(encoding="utf-8").splitlines()[0])
    assert record["corpus_id"] == CORPUS_ID
    assert record["source_chapter_sha256"] == {FILE: SHA}


def test_malformed_sha_quarantined(tmp_path):
    drafts, quarantine, generated, out = run_process(tmp_path, {FILE: "abc"})

    assert generated == 1                        # parsed, then rejected at DTO construction
    assert drafts == []
    assert len(quarantine) == 1
    assert not out.exists() or out.read_text(encoding="utf-8") == ""   # nothing written


# =====================================================================================
# The flow, with the API faked
# =====================================================================================
class _NoSleepTime:
    """
    Stand-in for `time` inside the generation module ONLY: sleep is a no-op, everything
    else is real. Patching time.sleep itself would patch the global time module, and
    Prefect's own retry backoff would stop waiting too.
    """
    def __getattr__(self, name):
        return getattr(_real_time, name)

    def sleep(self, *_):
        pass


@pytest.fixture
def gen_env(tmp_path, monkeypatch, prefect_backend):  # pylint: disable=unused-argument
    """
    Everything the flow needs, offline, in tmp_path. Returns a namespace with:
      run(fake_call, chapters, batch_size, tasks) -> NS(run_id, status, actuals, calls,
                                                 quarantine, questions, manifest, log_text)
    """
    # invented chapter files (named like the real corpus so get_chapters selects them)
    books = tmp_path / "books"
    books.mkdir()
    for n in range(1, 7):
        (books / f"prisoner_of_azkaban_chapter_{n:02d}.txt").write_text(
            f"Invented chapter {n}. Invented test door {n} was painted blue.", encoding="utf-8")

    dirs = {name: tmp_path / name for name in ("runs", "output", "manifests", "logs")}
    for d in dirs.values():
        d.mkdir()

    # the outside world, replaced
    monkeypatch.setattr(gen, "determine_target_folder", lambda target_books: books)
    monkeypatch.setattr(gen, "run_preflight", lambda folder, paths: PreflightResult(
        corpus_id=CORPUS_ID, chapter_sha256={p.name: SHA for p in paths}))
    monkeypatch.setattr(gen, "configure_api", lambda *a, **k: None)          # no API key needed
    monkeypatch.setattr(gen, "measure_template_tokens", lambda *a, **k: 100)  # no count_tokens call
    monkeypatch.setattr(gen, "time", _NoSleepTime())                          # no RPM pacing
    # the report shows the output folder relative to PROJECT_ROOT; tmp_path is outside the
    # repo, so point PROJECT_ROOT at tmp_path for the test (restored afterwards)
    monkeypatch.setattr(gen.nb_cfg, "PROJECT_ROOT", tmp_path)

    prefect_logger = logging.getLogger("prefect")
    handlers_before = list(prefect_logger.handlers)

    def read_jsonl(path):
        if not path.exists():
            return []
        return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]

    def run(fake_call, chapters=1, batch_size=2, tasks=("FR_Generation",)):
        monkeypatch.setattr(gen, "make_api_call", fake_call)
        # the fixture plays the caller: it starts the run (run id + file logging), as
        # __main__ and the orchestrator do, then hands the run id to the flow
        run_id, log_path = gen.start_run(is_trial=True, logs_dir=dirs["logs"])
        result = gen.generation_pass(
            run_id=run_id,
            target_books=[Book.BOOK_3], tasks_to_run=list(tasks),
            chapter_limit=chapters, batch_size=batch_size,
            runs_dir=dirs["runs"], output_dir=dirs["output"],
            manifests_dir=dirs["manifests"])
        receipt = json.loads(result.receipt_path.read_text(encoding="utf-8"))
        assert receipt["run_id"] == run_id          # the flow used the id it was given
        # the PassResult envelope agrees with what the pass wrote
        assert result.llm_pass == "generation"
        assert receipt["status"] == result.status.value
        assert len(result.questions) == receipt["actuals"]["records_written"]
        manifest_path = dirs["manifests"] / f"{run_id}_generation_manifest.json"
        return NS(
            run_id=run_id,
            status=result.status,
            actuals=receipt["actuals"],
            calls=read_jsonl(dirs["runs"] / receipt["calls_file"]),
            quarantine=read_jsonl(dirs["runs"] / f"{run_id}_generation_quarantine.jsonl"),
            questions=[q for p in sorted(dirs["output"].glob(f"{run_id}_*.jsonl"))
                       for q in read_jsonl(p)],
            question_files=sorted(p.name for p in dirs["output"].glob(f"{run_id}_*.jsonl")),
            manifest=(json.loads(manifest_path.read_text(encoding="utf-8"))
                      if manifest_path.exists() else None),
            log_text=log_path.read_text(encoding="utf-8") if log_path.exists() else "",
        )

    yield NS(run=run)

    # start_run attaches a file handler to the process-wide "prefect" logger on every run;
    # remove ours so later tests don't keep writing to this test's log file
    for handler in list(prefect_logger.handlers):
        if handler not in handlers_before:
            prefect_logger.removeHandler(handler)
            handler.close()


def returns(response):
    """A fake make_api_call that always returns `response`."""
    return lambda *a, **k: response


def raise_transport(*a, **k):
    raise RuntimeError("simulated transport failure")


# --- happy path ----------------------------------------------------------------------
def test_flow_happy_path_writes_questions_with_lineage(gen_env, fake):
    result = gen_env.run(returns(fake.text_response(json.dumps([make_question(1),
                                                                make_question(2)]))),
                         chapters=2)
    assert result.actuals["failed_calls"] == {}
    assert result.actuals["records_written"] == 2
    assert result.actuals["record_accounting_consistent"] is True
    assert result.actuals["calls_needing_attention"] == []     # nothing lost, no rows
    assert result.status is PassStatus.SUCCESS
    assert result.actuals["strategy_stops"] == {}               # breaker exists, never tripped
    assert result.quarantine == []
    assert len(result.questions) == 2
    expected = {"prisoner_of_azkaban_chapter_01.txt": SHA,
                "prisoner_of_azkaban_chapter_02.txt": SHA}
    assert result.manifest["scope"]["source_text_transforms"] == ["curl_double_quotes"]
    for q in result.questions:
        assert q["corpus_id"] == CORPUS_ID
        assert q["source_chapter_sha256"] == expected      # the call's whole batch
    assert result.manifest["scope"]["corpus_id"] == CORPUS_ID
    assert result.manifest["scope"]["chapter_sha256"] == expected

def test_flow_writes_one_questions_file_per_pass(gen_env, fake):
    """Several calls (2 batches x 2 types) append to one file for the pass."""
    result = gen_env.run(returns(fake.text_response(json.dumps([make_question(1),
                                                                make_question(2)]))),
                         chapters=4, batch_size=2, tasks=("FR_Generation", "EX_Generation"))
    assert result.question_files == [f"{result.run_id}_generation_questions.jsonl"]
    assert len(result.questions) == result.actuals["records_written"] == 8
    assert {c["output_file"] for c in result.calls} == set(result.question_files)

# --- call-level failures (no records came back) --------------------------------------
CALL_LEVEL = [
    # (id, make_api_call builder (takes `fake`), mode, tokens recorded?, raw evidence kept?)
    ("transport", lambda f: raise_transport, FailureMode.TRANSPORT, False, False),
    ("no_candidates", lambda f: returns(f.resp([], None, prompt_feedback="block_reason: SAFETY")),
     FailureMode.NO_CANDIDATES, True, False),
    ("unparseable: not JSON", lambda f: returns(f.text_response("not json")),
     FailureMode.UNPARSEABLE, True, True),
    ("unparseable: wrong shape", lambda f: returns(f.text_response(json.dumps({"question": "x"}))),
     FailureMode.UNPARSEABLE, True, True),
    ("empty result", lambda f: returns(f.text_response("[]")),
     FailureMode.EMPTY_RESULT, True, True),
]


@pytest.mark.parametrize("label, build, mode, has_tokens, has_raw", CALL_LEVEL,
                         ids=[c[0] for c in CALL_LEVEL])
def test_flow_call_level_failure(gen_env, fake, label, build, mode, has_tokens, has_raw):
    result = gen_env.run(build(fake))
    assert result.actuals["failed_calls"] == {mode.value: 1}, label
    assert len(result.calls) == 1
    call = result.calls[0]
    assert call["failure_mode"] == mode.value
    assert call["records_written"] == 0
    assert call["all_rejected"] is None                # doesn't apply to failed calls
    assert bool(call["tokens"]) is has_tokens
    assert len(result.quarantine) == 1
    entry = result.quarantine[0]
    assert entry["failure_mode"] == mode.value
    assert entry["record_ids"] is None                 # failed before any DTO existed
    assert (entry["raw_record"] is not None) is has_raw
    assert result.questions == []
    # one attention row: the call's chapters, no record count (generation has no input set)
    assert result.actuals["calls_needing_attention"] == [{
        "call_id": call["call_id"], "question_type": call["question_type"],
        "location": call["source_files"], "cause": mode.value, "lost": None, "out_of": None}]


# --- record-level failures (records came back, some failed DTO validation) -----------
def test_flow_all_records_rejected(gen_env, fake):
    result = gen_env.run(returns(fake.text_response(json.dumps([BAD]))))
    assert result.actuals["failed_calls"] == {}        # not a call-level failure
    call = result.calls[0]
    assert call["failure_mode"] is None
    assert call["all_rejected"] is True
    assert call["records_written"] == 0
    assert call["quarantined"] == {FailureMode.DTO_CONSTRUCTION.value: 1}
    assert len(result.quarantine) == 1
    assert result.quarantine[0]["record_ids"]          # record-level: the record's syn_id
    assert result.quarantine[0]["raw_record"]
    [row] = result.actuals["calls_needing_attention"]
    assert (row["cause"], row["lost"], row["out_of"]) == (
        {FailureMode.DTO_CONSTRUCTION.value: 1}, 1, 1)


@pytest.mark.parametrize("records, expect_warning", [
    ([make_question(1), BAD, BAD, BAD], True),         # 75% rejected >= threshold
    ([make_question(1), make_question(2), BAD], False),   # 33% rejected < threshold
], ids=["high rejection warns", "low rejection silent"])
def test_flow_partial_rejection(gen_env, fake, records, expect_warning):
    n_bad = sum(r is BAD for r in records)
    rate = n_bad / len(records)
    assert (rate >= gen.REJECTION_RATE_THRESHOLD) is expect_warning, \
        f"scenario assumes threshold {gen.REJECTION_RATE_THRESHOLD}"

    result = gen_env.run(returns(fake.text_response(json.dumps(records))))
    call = result.calls[0]
    assert result.actuals["failed_calls"] == {}
    assert call["failure_mode"] is None
    assert call["all_rejected"] is False               # some records were written
    assert call["records_written"] == len(records) - n_bad
    assert call["quarantined"] == {FailureMode.DTO_CONSTRUCTION.value: n_bad}
    assert len(result.quarantine) == n_bad
    assert ("high rejection rate" in result.log_text) is expect_warning
    # listed whatever the rate: the attention list applies no threshold
    [row] = result.actuals["calls_needing_attention"]
    assert (row["cause"], row["lost"], row["out_of"]) == (
        {FailureMode.DTO_CONSTRUCTION.value: n_bad}, n_bad, len(records))


# --- circuit breaker -------------------------------------------------------------------
def test_flow_circuit_breaker_stops_after_max_failures(gen_env):
    # 6 one-chapter calls, every call fails -> the strategy stops after MAX_FAILURES
    result = gen_env.run(raise_transport, chapters=6, batch_size=1)
    assert len(result.calls) == gen.MAX_FAILURES
    assert result.actuals["failed_calls"] == {FailureMode.TRANSPORT.value: gen.MAX_FAILURES}
    assert len(result.actuals["calls_needing_attention"]) == gen.MAX_FAILURES
    # the stop is recorded: the 6th chapter was never sent; the streak is all transport
    assert result.actuals["strategy_stops"] == {"FR": {
        "chapters_not_attempted": ["prisoner_of_azkaban_chapter_06.txt"],
        "failure_streak": {FailureMode.TRANSPORT.value: gen.MAX_FAILURES},
        "max_failures": gen.MAX_FAILURES}}
    assert result.status is PassStatus.FAILED          # stopped AND nothing saved: FAILED wins


def test_flow_breaker_not_tripped_when_last_batch_fails(gen_env):
    # exactly MAX_FAILURES chapters, all fail: the 5th failure is on the last batch, so
    # there is no next iteration for the breaker to stop; nothing was skipped
    result = gen_env.run(raise_transport, chapters=gen.MAX_FAILURES, batch_size=1)
    assert len(result.calls) == gen.MAX_FAILURES
    assert result.actuals["strategy_stops"] == {}
    assert result.status is PassStatus.FAILED


def test_flow_partial_when_one_type_stops_and_another_saves(gen_env, fake):
    # EX runs first (config order) and every call fails -> EX stops before chapter 6;
    # FR then runs and saves questions -> the pass is PARTIAL
    good = fake.text_response(json.dumps([make_question(1)]))
    count = {"n": 0}

    def first_calls_fail(*a, **k):
        count["n"] += 1
        if count["n"] <= gen.MAX_FAILURES:
            raise RuntimeError("simulated transport failure")
        return good

    result = gen_env.run(first_calls_fail, chapters=6, batch_size=1,
                         tasks=("EX_Generation", "FR_Generation"))
    assert result.status is PassStatus.PARTIAL
    stops = result.actuals["strategy_stops"]
    assert list(stops) == ["EX"]                       # FR completed, so it is not listed
    assert stops["EX"]["chapters_not_attempted"] == ["prisoner_of_azkaban_chapter_06.txt"]
    assert stops["EX"]["failure_streak"] == {FailureMode.TRANSPORT.value: gen.MAX_FAILURES}
    assert result.actuals["records_written"] == 6      # FR: one question per chapter


def test_start_run_mints_id_and_attaches_file_logging(tmp_path):
    prefect_logger = logging.getLogger("prefect")
    before = list(prefect_logger.handlers)
    try:
        trial_id, log_path = gen.start_run(is_trial=True, logs_dir=tmp_path)
        real_id, _ = gen.start_run(is_trial=False, logs_dir=tmp_path)
        assert trial_id.startswith("test") and real_id.startswith("run")
        assert trial_id != real_id                       # a fresh id per run
        assert log_path == tmp_path / f"{trial_id}.log"
        # the announcement is written to the file the handler just attached
        assert trial_id in log_path.read_text(encoding="utf-8")
    finally:
        for handler in list(prefect_logger.handlers):
            if handler not in before:
                prefect_logger.removeHandler(handler)
                handler.close()


# =====================================================================================
# Run-level helpers: resolve_run_dirs, add_generation_args, run_cli
# =====================================================================================
FLOW_DIR_KEYS = {"runs_dir", "checkpoints_dir", "output_dir", "manifests_dir"}


@pytest.fixture
def fake_dirs(tmp_path, monkeypatch):
    """Point the trial and real folder constants at tmp_path. Real folders are NOT created."""
    names = ("logs", "runs", "checkpoints", "output", "manifests")
    trial = {name: tmp_path / "trial" / name for name in names}
    real = {name: tmp_path / "real" / name for name in names}
    monkeypatch.setattr(gen.nb_cfg, "TRIAL_LOGS_DIR", trial["logs"])
    monkeypatch.setattr(gen.nb_cfg, "TRIAL_RUNS_DIR", trial["runs"])
    monkeypatch.setattr(gen.nb_cfg, "TRIAL_GENERATED_CHECKPOINTS_DIR", trial["checkpoints"])
    monkeypatch.setattr(gen.nb_cfg, "TRIAL_GENERATED_OUTPUT_DIR", trial["output"])
    monkeypatch.setattr(gen.nb_cfg, "TRIAL_MANIFESTS_DIR", trial["manifests"])
    monkeypatch.setattr(gen, "LOGS_DIR", real["logs"])
    monkeypatch.setattr(gen, "RUNS_DIR", real["runs"])
    monkeypatch.setattr(gen, "CHECKPOINTS_DIR", real["checkpoints"])
    monkeypatch.setattr(gen, "OUTPUT_DIR", real["output"])
    monkeypatch.setattr(gen, "MANIFESTS_DIR", real["manifests"])
    return NS(trial=trial, real=real)


def test_resolve_run_dirs_trial_creates_folders(fake_dirs):
    logs_dir, flow_dirs = gen.resolve_run_dirs(is_trial=True)

    assert logs_dir == fake_dirs.trial["logs"]
    assert set(flow_dirs) == FLOW_DIR_KEYS              # keys match the flows' parameters
    assert flow_dirs["runs_dir"] == fake_dirs.trial["runs"]
    assert flow_dirs["output_dir"] == fake_dirs.trial["output"]
    assert flow_dirs["checkpoints_dir"] == fake_dirs.trial["checkpoints"]
    missing = [name for name, d in fake_dirs.trial.items() if not d.is_dir()]
    assert missing == []   # all five created

def test_resolve_run_dirs_real_returns_existing_folders(fake_dirs):
    for d in fake_dirs.real.values():
        d.mkdir(parents=True)

    logs_dir, flow_dirs = gen.resolve_run_dirs(is_trial=False)

    assert logs_dir == fake_dirs.real["logs"]
    assert flow_dirs == {"runs_dir": fake_dirs.real["runs"],
                         "checkpoints_dir": fake_dirs.real["checkpoints"],
                         "output_dir": fake_dirs.real["output"],
                         "manifests_dir": fake_dirs.real["manifests"]}


def test_resolve_run_dirs_real_missing_folder_raises_and_creates_nothing(fake_dirs):
    for name in ("logs", "runs", "checkpoints", "manifests"):          # "output" left missing
        fake_dirs.real[name].mkdir(parents=True)

    with pytest.raises(FileNotFoundError, match=re.escape(str(fake_dirs.real["output"]))):
        gen.resolve_run_dirs(is_trial=False)
    assert not fake_dirs.real["output"].exists()        # fail fast: not created behind your back


def test_real_folder_constants_point_into_08_generated_subfolders():
    """The fake_dirs fixture replaces these constants, so the real values need their own check."""
    assert gen.OUTPUT_DIR == gen.nb_cfg.GENERATED_OUTPUT_DIR
    assert gen.CHECKPOINTS_DIR == gen.nb_cfg.GENERATED_CHECKPOINTS_DIR
    assert gen.OUTPUT_DIR.parent == gen.CHECKPOINTS_DIR.parent == gen.nb_cfg.GENERATED_QUESTIONS_DIR

def make_parser():
    parser = argparse.ArgumentParser()
    gen.add_generation_args(parser)
    return parser


def test_add_generation_args_defaults():
    args = make_parser().parse_args(["--books", "BOOK_3"])
    assert args.books == ["BOOK_3"]
    assert args.tasks is None and args.chapters is None and args.limit is None
    assert args.batch_size == 1          # the decided default: one chapter per call


@pytest.mark.parametrize("argv, code", [
    (["--help"], 0),                    # help printed, success
    ([], 2),                            # --books missing: usage error
    (["--books", "BOOK_9"], 2),         # not an allowed choice
])
def test_argparse_exits_pass_through_run_cli(argv, code):
    def main():
        make_parser().parse_args(argv)
        return gen.EXIT_SUCCESS

    with pytest.raises(SystemExit) as exc:
        gen.run_cli(main)
    assert exc.value.code == code       # argparse's own code, not turned into a crash (1)


class _RecordList(logging.Handler):
    """Minimal handler that keeps every record it receives."""
    def __init__(self):
        super().__init__(level=logging.DEBUG)
        self.records: list[logging.LogRecord] = []

    def emit(self, record):
        self.records.append(record)


@pytest.fixture
def prefect_records():
    """Records logged on the "prefect" logger during the test.

    Uses its own handler rather than caplog: caplog swaps its handler between the
    setup and call phases, so a handler grabbed in a fixture misses the test's logs.
    """
    prefect_logger = logging.getLogger("prefect")
    handler = _RecordList()
    prefect_logger.addHandler(handler)
    try:
        yield handler.records
    finally:
        prefect_logger.removeHandler(handler)


@pytest.mark.parametrize("code", [gen.EXIT_SUCCESS, gen.EXIT_PARTIAL, gen.EXIT_FAILED])
def test_run_cli_exits_with_main_return_code(code, prefect_records):
    with pytest.raises(SystemExit) as exc:
        gen.run_cli(lambda: code)
    assert exc.value.code == code
    assert prefect_records == []        # a normal return logs nothing extra


def test_run_cli_ctrl_c_exits_130_with_a_warning(prefect_records):
    def main():
        raise KeyboardInterrupt

    with pytest.raises(SystemExit) as exc:
        gen.run_cli(main)
    assert exc.value.code == gen.EXIT_INTERRUPTED == 130
    assert [r.levelno for r in prefect_records] == [logging.WARNING]


def test_run_cli_crash_exits_1_and_logs_the_traceback(prefect_records):
    def main():
        raise ValueError("invented failure")

    with pytest.raises(SystemExit) as exc:
        gen.run_cli(main)
    assert exc.value.code == gen.EXIT_CRASH == 1
    [record] = prefect_records
    assert record.levelno == logging.ERROR
    assert record.exc_info is not None                  # traceback attached (logger.exception)
    assert record.exc_info[0] is ValueError


# --- curly quotes in transit: curl_double_quotes / straighten_* ---

@pytest.mark.parametrize(
    "raw, expected",
    [
        ('"Hello," she said.', '“Hello,” she said.'),
        ('He said, "Wait."', 'He said, “Wait.”'),
        ('"One paragraph.\n\n"Next paragraph."', '“One paragraph.\n\n“Next paragraph.”'),
        ('"I was going to—"', '“I was going to—”'),
        ('"Well..."', '“Well...”'),
        ('("Aside")', '(“Aside”)'),
        ("It's the cat's bowl.", "It's the cat's bowl."),
        ("No speech here.", "No speech here."),
    ],
    ids=[
        "opens_at_start",
        "opens_after_space",
        "speech_over_two_paragraphs",
        "interrupted_speech_closes",
        "trailing_off_closes",
        "opens_after_bracket",
        "apostrophes_unchanged",
        "no_quotes_unchanged",
    ],
)
def test_curl_double_quotes(raw, expected):
    assert gen.curl_double_quotes(raw) == expected


def test_curl_double_quotes_leaves_no_straight_double_quotes():
    text = 'A "b" c.\n"d" e "f."\n"g'
    assert '"' not in gen.curl_double_quotes(text)


def test_prepare_prompt_sends_curled_text_and_leaves_file_unchanged(tmp_path):
    original = '"Hello," she said.\n'
    chapter = tmp_path / "BOOK_X_chapter_1.txt"
    chapter.write_text(original, encoding="utf-8")
    prompt = tmp_path / "prompt.txt"
    prompt.write_text("{valid_source_list}\n---\n{source_text}", encoding="utf-8")

    result = gen.prepare_prompt.fn([chapter], prompt)

    assert "“Hello,” she said." in result
    assert chapter.read_text(encoding="utf-8") == original


def test_straighten_double_quotes_reverses_both_directions():
    assert gen.straighten_double_quotes("“Hi,” he said.”") == '"Hi," he said."'


@pytest.mark.parametrize(
    "text",
    [
        '"Hello," she said. "Wait."',
        'He left."Come back!"',
        '"Speech over\n\n"two paragraphs."',
        "No quotes, but it's got apostrophes.",
    ],
    ids=["dialogue", "glued_boundary", "multi_paragraph", "no_double_quotes"],
)
def test_curl_then_straighten_round_trips(text):
    """The pair must cancel out: what the model sees is converted back at parsing.

    Holds because the corpus has no curly quotes (checked on all 96 chapters).
    """
    assert gen.straighten_double_quotes(gen.curl_double_quotes(text)) == text


def test_straighten_record_quotes_only_changes_quote_fields():
    record = {
        "source_quote": "“Wait,” she said.",
        "question": "Who said “Wait”?",   # not a quote field: left as is
        "mcq_options": ["“A”", "B"],
        "count": 3,
    }
    assert gen.straighten_record_quotes(record) == {
        "source_quote": '"Wait," she said.',
        "question": "Who said “Wait”?",
        "mcq_options": ["“A”", "B"],
        "count": 3,
    }


@pytest.mark.parametrize(
    "record",
    [{"question": "Q"}, {"source_quote": None}, {"source_quote": 42}],
    ids=["missing_field", "none_value", "non_string_value"],
)
def test_straighten_record_quotes_leaves_malformed_records_for_dto_check(record):
    assert gen.straighten_record_quotes(record) == record


# --- schema truncation guard: quote_looks_truncated ---

@pytest.mark.parametrize(
    "quote, expected",
    [
        ("Invented line ends on a comma,", True),
        ("Invented narration before speech:", True),
        ("Invented line, comma then spaces,   ", True),
        ("Invented sentence.", False),
        ("Invented shout!", False),
        ("Invented interruption-", False),
        ('Invented quote with its mark."', False),
        ("Invented partial quote stops mid word", False),
        (None, False),
        (42, False),
    ],
    ids=["comma", "colon", "comma_trailing_space", "full_stop", "exclamation",
         "dash", "speech_mark", "letter", "none", "not_a_string"],
)
def test_quote_looks_truncated(quote, expected):
    assert gen.quote_looks_truncated(quote) is expected


def test_truncated_quote_quarantined_not_written(tmp_path):
    question = make_question()
    question["source_quote"] = "Invented speech cut short,"
    out = tmp_path / "q.jsonl"

    drafts, quarantine, generated = gen.process_and_save_response(
        run_id="run", batch_id="batch", call_id="call", llm_pass="generation",
        parsed_response=[question, make_question(2)],
        output_file=out,
        full_metadata=make_metadata({FILE: SHA}),
        finish_reason="STOP",
        logger=logging.getLogger("test"),
    )

    assert generated == 2
    assert len(drafts) == 1                       # the good record still goes through
    assert len(quarantine) == 1
    assert quarantine[0].failure_mode == FailureMode.TRUNCATED_QUOTE
    assert quarantine[0].record_ids == ["run_batch_call_0"]
    assert len(out.read_text(encoding="utf-8").splitlines()) == 1   # only the good one written

# --- oversized-quote guard: quote_is_oversized ---

def test_max_source_quote_chars_default():
    # Pinned: changing the limit should be a decision, so this test must change with it
    assert gen.MAX_SOURCE_QUOTE_CHARS == 1000


@pytest.mark.parametrize(
    "quote, expected",
    [
        ("x" * 999, False),
        ("x" * 1000, False),          # at the limit: allowed
        ("x" * 1001, True),
        ("Invented short quote.", False),
        (None, False),
        (42, False),
    ],
    ids=["under_limit", "at_limit", "over_limit", "short", "none", "not_a_string"],
)
def test_quote_is_oversized(quote, expected):
    assert gen.quote_is_oversized(quote) is expected


def test_oversized_quote_quarantined_not_written(tmp_path):
    question = make_question()
    question["source_quote"] = "Invented sentence that runs on. " * 40   # ~1,300 characters
    out = tmp_path / "q.jsonl"

    drafts, quarantine, generated = gen.process_and_save_response(
        run_id="run", batch_id="batch", call_id="call", llm_pass="generation",
        parsed_response=[question, make_question(2)],
        output_file=out,
        full_metadata=make_metadata({FILE: SHA}),
        finish_reason="STOP",
        logger=logging.getLogger("test"),
    )

    assert generated == 2
    assert len(drafts) == 1                       # the good record still goes through
    assert len(quarantine) == 1
    assert quarantine[0].failure_mode == FailureMode.OVERSIZED_QUOTE
    assert quarantine[0].record_ids == ["run_batch_call_0"]
    assert len(out.read_text(encoding="utf-8").splitlines()) == 1   # only the good one written

# --- mcq_options shuffle: shuffle_mcq_options ---

OPTIONS = ["Blue", "Red", "Green", "Gold"]


def test_shuffle_mcq_options_same_seed_same_order():
    # Seeded: reprocessing the same response gives the same order
    assert gen.shuffle_mcq_options(OPTIONS, "seed") == gen.shuffle_mcq_options(OPTIONS, "seed")


def test_shuffle_mcq_options_keeps_the_options_and_leaves_the_input_unchanged():
    original = list(OPTIONS)
    shuffled = gen.shuffle_mcq_options(original, "seed")
    assert sorted(shuffled) == sorted(OPTIONS)
    assert original == OPTIONS                      # a new list, the input isn't shuffled in place


def test_shuffle_mcq_options_moves_the_answer_to_every_position():
    # Across records, the first option lands in all four positions: it really shuffles
    positions = {gen.shuffle_mcq_options(OPTIONS, f"record_{i}").index("Blue") for i in range(40)}
    assert positions == {0, 1, 2, 3}


def make_mcq_question(n: int = 1) -> dict:
    question = make_question(n)
    question.update(question_type="MCQ", answer="Blue", mcq_options=list(OPTIONS))
    return question


def process(tmp_path, questions, question_type):
    metadata = make_metadata({FILE: SHA})
    metadata["question_type"] = question_type
    out = tmp_path / "q.jsonl"
    drafts, quarantine, _ = gen.process_and_save_response(
        run_id="run", batch_id="batch", call_id="call", llm_pass="generation",
        parsed_response=questions,
        output_file=out,
        full_metadata=metadata,
        finish_reason="STOP",
        logger=logging.getLogger("test"),
    )
    written = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
    return drafts, quarantine, written


def test_mcq_options_shuffled_by_syn_id_before_writing(tmp_path):
    drafts, quarantine, written = process(tmp_path, [make_mcq_question()], "MCQ")

    assert quarantine == []
    [record] = written
    expected = gen.shuffle_mcq_options(OPTIONS, "run_batch_call_0")  # seed: the record's syn_id
    assert expected != OPTIONS                                       # so the test can see a shuffle
    assert record["mcq_options"] == expected
    assert drafts[0].mcq_options == expected                         # written record and DTO match
    assert record["answer"] == "Blue"                               # the answer is matched by text


def test_fr_record_has_no_options_to_shuffle(tmp_path):
    drafts, quarantine, written = process(tmp_path, [make_question()], "FR")

    assert quarantine == []
    assert written[0]["mcq_options"] is None
    assert drafts[0].mcq_options is None
