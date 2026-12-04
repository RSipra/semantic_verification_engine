"""
Unit tests for the helpers shared by the generation and enrichment pipelines.

The helpers live in generate_questions.py for now; this module moves with them when
they are extracted into a common pipeline module.

Replaces scratchpad_newsdk.py sections 1-4 and the build_quarantine_entry /
write_quarantine checks in scratchpad.py.
"""
# pylint: disable=missing-function-docstring   # test names describe the check
import json
import logging
from types import SimpleNamespace as NS
from typing import cast

import pytest
from pydantic import ValidationError
from google import genai

import scripts.pipelines.generate_questions.generate_questions as gen
from core.constants import QuestionType
from core.telemetry import FailureMode, QuarantineEntry


# =====================================================================================
# check_response_usable
# =====================================================================================
# (label, builder, expected usable, expected finish_reason); builder takes the `fake` fixture
USABLE_CASES = [
    ("prompt blocked: no candidates",
     lambda f: f.resp([], None, prompt_feedback="block_reason: SAFETY"), False, None),
    ("output blocked: SAFETY with text",
     lambda f: f.resp([f.cand("SAFETY", [NS(text="partial")])], "partial"), False, "SAFETY"),
    ("recitation: RECITATION with text",
     lambda f: f.resp([f.cand("RECITATION", [NS(text="partial")])], "partial"), False, "RECITATION"),
    ("unknown reason: OTHER with text",
     lambda f: f.resp([f.cand("OTHER", [NS(text="partial")])], "partial"), False, "OTHER"),
    ("empty parts",
     lambda f: f.resp([f.cand("STOP", [])], None), False, "STOP"),
    ("no content",
     lambda f: f.resp([f.cand("STOP", None)], None), False, "STOP"),
    ("no finish_reason",
     lambda f: f.resp([f.cand(None, [NS(text="[]")])], "[]"), False, None),
    ("parts but no text",
     lambda f: f.resp([f.cand("STOP", [NS(text=None)])], None), False, "STOP"),
    ("truncated: MAX_TOKENS with text (passed on to the parser)",
     lambda f: f.resp([f.cand("MAX_TOKENS", [NS(text='[{"q": "x"')])], '[{"q": "x"'),
     True, "MAX_TOKENS"),
    ("usable",
     lambda f: f.resp([f.cand("STOP", [NS(text='[{"q": "x"}]')])], '[{"q": "x"}]'), True, "STOP"),
]


@pytest.mark.parametrize("label, build, exp_usable, exp_finish", USABLE_CASES,
                         ids=[c[0] for c in USABLE_CASES])
def test_check_response_usable(fake, label, build, exp_usable, exp_finish):
    usable, finish_reason, _ = gen.check_response_usable(build(fake))
    assert usable is exp_usable, label
    assert finish_reason == exp_finish, label


def test_check_response_usable_returns_prompt_feedback(fake):
    _, _, feedback = gen.check_response_usable(
        fake.resp([], None, prompt_feedback="block_reason: SAFETY"))
    assert feedback == "block_reason: SAFETY"


# =====================================================================================
# calculate_token_metrics
# =====================================================================================
TOKEN_KEYS = {"1_input_template", "2_input_payload", "3_input_cached_actual",
              "4_output_candidates", "5_total_tokens", "6_thinking_actual",
              "7_other_processing", "8_tool_use_prompt"}


def test_token_metrics_identity_holds(fake, plain_logger):
    t = gen.calculate_token_metrics(
        fake.resp([], None, usage_metadata=fake.usage(prompt=6612, candidates=708, cached=4037)),
        template_token_count=1500)
    assert set(t) == TOKEN_KEYS
    assert t["1_input_template"] == 1500
    assert t["1_input_template"] + t["2_input_payload"] == 6612
    assert t["3_input_cached_actual"] <= t["1_input_template"] + t["2_input_payload"]  # a subset
    assert t["7_other_processing"] == 0
    assert t["5_total_tokens"] == (t["1_input_template"] + t["2_input_payload"]
                                   + t["4_output_candidates"] + t["6_thinking_actual"]
                                   + t["7_other_processing"] + t["8_tool_use_prompt"])


def test_token_metrics_tool_use_counted_not_left_in_other(fake, plain_logger):
    t = gen.calculate_token_metrics(fake.resp([], None, usage_metadata=fake.usage(tool_use=7)), 0)
    assert t["8_tool_use_prompt"] == 7
    assert t["7_other_processing"] == 0


def test_token_metrics_unexplained_tokens_warn(fake, plain_logger, caplog):
    with caplog.at_level(logging.WARNING, logger=plain_logger.name):
        t = gen.calculate_token_metrics(fake.resp([], None, usage_metadata=fake.usage(total=40)), 0)
    assert t["7_other_processing"] == 40 - 15
    assert "unexplained tokens" in caplog.text


def test_token_metrics_payload_floored_at_zero(fake, plain_logger):
    # template measured larger than the whole prompt: payload must not go negative
    t = gen.calculate_token_metrics(fake.resp([], None, usage_metadata=fake.usage(prompt=10)), 50)
    assert t["2_input_payload"] == 0


def test_token_metrics_all_none_usage_reads_as_zero(fake, plain_logger):
    none_usage = NS(prompt_token_count=None, candidates_token_count=None,
                    cached_content_token_count=None, thoughts_token_count=None,
                    tool_use_prompt_token_count=None, total_token_count=None)
    t = gen.calculate_token_metrics(fake.resp([], None, usage_metadata=none_usage), 0)
    assert all(v == 0 for v in t.values()), t


def test_token_metrics_no_usage_metadata_reads_as_zero(plain_logger):
    response = NS(candidates=[], prompt_feedback=None, text=None, usage_metadata=None)
    t = gen.calculate_token_metrics(response, 0)
    assert all(v == 0 for v in t.values()), t


# =====================================================================================
# measure_template_tokens  (.fn = the plain function, bypassing Prefect)
# =====================================================================================
class FakeClient:
    """Stands in for genai.Client: client.models.count_tokens(...) -> NS(total_tokens=...)."""
    def __init__(self, total):
        self.calls = 0
        self._total = total
        self.models = NS(count_tokens=self._count)

    def _count(self, model, contents):   # pylint: disable=unused-argument
        self.calls += 1
        return NS(total_tokens=self._total)


def test_measure_template_tokens_empty_template_raises_before_api_call(tmp_path):
    template = tmp_path / "empty.txt"
    template.write_text("   \n", encoding="utf-8")
    client = FakeClient(total=123)
    with pytest.raises(ValueError, match="empty"):
        gen.measure_template_tokens.fn(cast(genai.Client, client), "model-x", template)
    assert client.calls == 0


def test_measure_template_tokens_no_total_raises(tmp_path):
    template = tmp_path / "template.txt"
    template.write_text("Write questions about {source_text}", encoding="utf-8")
    with pytest.raises(ValueError, match="no total"):
        gen.measure_template_tokens.fn(cast(genai.Client, FakeClient(total=None)), "model-x", template)


def test_measure_template_tokens_returns_count(tmp_path):
    template = tmp_path / "template.txt"
    template.write_text("Write questions about {source_text}", encoding="utf-8")
    client = FakeClient(total=42)
    assert gen.measure_template_tokens.fn(cast(genai.Client, client), "model-x", template) == 42
    assert client.calls == 1


# =====================================================================================
# extract_json_from_response
# =====================================================================================
RECORDS = [{"question": "q1"}, {"question": "q2"}]


@pytest.mark.parametrize("text", [
    json.dumps(RECORDS),                                   # plain JSON array
    f"```json\n{json.dumps(RECORDS)}\n```",                # fenced in markdown
    f"Here are the questions:\n{json.dumps(RECORDS)}\nDone.",   # wrapped in prose
], ids=["plain", "fenced", "wrapped"])
def test_extract_json_returns_records(text):
    assert gen.extract_json_from_response(text) == RECORDS


def test_extract_json_not_json_raises_decode_error():
    with pytest.raises(json.JSONDecodeError):
        gen.extract_json_from_response("not json at all")


@pytest.mark.parametrize("text", [
    json.dumps({"question": "x"}),                                       # single object
    json.dumps(["47", "Forty-seven"]),                                   # list of strings
    json.dumps({"question_id": "q1", "answer_variations": ["47", "Forty-seven"]}),  # inner list
    json.dumps([[{"question": "x"}]]),                                   # nested list
], ids=["single object", "list of strings", "inner list in object", "nested list"])
def test_extract_json_wrong_shape_raises_value_error(text):
    with pytest.raises(ValueError, match="array of objects"):
        gen.extract_json_from_response(text)


# =====================================================================================
# build_quarantine_entry
# =====================================================================================
EDGE = gen.RAW_RESPONSE_EDGE_CHAR_CAP
MARKER = "\n...[truncated]...\n"


def make_entry(raw: str | dict | None,
               error: Exception | str = ValueError("boom"),
               failure_mode: FailureMode = FailureMode.UNPARSEABLE) -> QuarantineEntry:
    """Entry with fixed context; only the evidence varies."""
    return gen.build_quarantine_entry(
        run_id="test_run", question_type=QuestionType.FR, call_id="call_test",
        llm_pass="generation", error=error, failure_mode=failure_mode,
        raw_record=raw, finish_reason="STOP", record_ids=["q1", "q2"])


@pytest.mark.parametrize("raw", [
    "",                              # empty string
    "x" * 100,                       # short string
    "a" * EDGE + "b" * EDGE,         # exactly at the boundary (2 * EDGE): kept whole
    {"syn_id": "q1", "question": "Who?", "answer": None},   # dict: never shortened
], ids=["empty", "short", "boundary", "dict"])
def test_quarantine_raw_record_kept_whole(raw):
    entry = make_entry(raw)
    assert entry.raw_record == raw
    assert entry.raw_record_truncated is False


def test_quarantine_no_evidence():
    entry = make_entry(None)
    assert isinstance(entry, QuarantineEntry)
    assert entry.raw_record is None
    assert entry.raw_record_truncated is None


def test_quarantine_one_over_boundary_drops_middle():
    entry = make_entry("a" * EDGE + "M" + "b" * EDGE)
    assert entry.raw_record_truncated is True
    assert entry.raw_record == "a" * EDGE + MARKER + "b" * EDGE


def test_quarantine_long_string_keeps_both_edges():
    entry = make_entry("S" * EDGE + "MIDDLE" * 1000 + "E" * EDGE)
    raw = entry.raw_record
    assert isinstance(raw, str)           # a truncated record is always text (narrows the type)
    assert len(raw) == 2 * EDGE + len(MARKER)
    assert raw.startswith("S" * EDGE)
    assert raw.endswith("E" * EDGE)
    assert "MIDDLE" not in raw  # pylint: disable=unsupported-membership-test  # str after isinstance


def test_quarantine_error_stored_as_text():
    assert make_entry(None).error == "boom"                       # exception -> its message
    entry = make_entry(None, error="no prompt feedback provided",
                       failure_mode=FailureMode.NO_CANDIDATES)
    assert entry.error == "no prompt feedback provided"           # plain string kept
    assert entry.failure_mode is FailureMode.NO_CANDIDATES


def test_quarantine_json_dump():
    dumped = make_entry(None).model_dump(mode="json")
    assert dumped["raw_record"] is None                           # None -> null
    assert dumped["failure_mode"] == FailureMode.UNPARSEABLE.value   # enum -> its value


# =====================================================================================
# write_quarantine
# =====================================================================================
def test_write_quarantine_appends_one_line_per_entry(tmp_path, plain_logger):
    entries = [make_entry(None), make_entry("raw text")]
    gen.write_quarantine(entries, "test_run", "generation", tmp_path)
    path = gen.build_run_artifact_path(tmp_path, "test_run", "generation", gen.QUARANTINE)
    lines = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines()]
    assert len(lines) == 2
    assert lines[1]["raw_record"] == "raw text"


def test_write_quarantine_empty_list_writes_nothing(tmp_path, plain_logger):
    gen.write_quarantine([], "test_run", "generation", tmp_path)
    assert list(tmp_path.iterdir()) == []

# =====================================================================================
# _call_loss_row: one row of the "calls needing attention" table
# =====================================================================================
# Call entries as save_run_completion reads them back: plain dicts, only the keys the
# helper uses. Generation entries have no records_sent (the model decides the yield).
DTO = FailureMode.DTO_CONSTRUCTION.value
FILES = ["book_chapter_01.txt", "book_chapter_02.txt"]


def gen_call(failure_mode=None, generated=None, quarantined=None):
    return {"call_id": "c1", "question_type": "EX", "source_files": FILES,
            "failure_mode": failure_mode, "records_generated": generated,
            "quarantined": quarantined}


def enr_call(failure_mode=None, sent=5, written=5, quarantined=None):
    return {"call_id": "c1", "question_type": "EX", "chunk_index": 3,
            "failure_mode": failure_mode, "records_sent": sent,
            "records_written": written, "quarantined": quarantined}


LOSS_ROWS = [
    # (id, call entry, is_gen, expected (location, cause, lost, out_of) or None)
    ("gen: failed call", gen_call(FailureMode.TRANSPORT.value), True,
     (FILES, FailureMode.TRANSPORT.value, None, None)),       # no count: chapters say it
    ("gen: nothing rejected", gen_call(generated=4, quarantined={}), True, None),
    ("gen: some rejected", gen_call(generated=10, quarantined={DTO: 3}), True,
     (FILES, {DTO: 3}, 3, 10)),
    ("gen: all rejected", gen_call(generated=4, quarantined={DTO: 4}), True,
     (FILES, {DTO: 4}, 4, 4)),
    ("enr: failed call", enr_call(FailureMode.ID_MISMATCH.value, written=0), False,
     (3, FailureMode.ID_MISMATCH.value, 5, 5)),               # the whole batch
    ("enr: nothing lost", enr_call(quarantined={}), False, None),
    ("enr: some rejected", enr_call(written=4, quarantined={DTO: 1}), False,
     (3, {DTO: 1}, 1, 5)),
    ("enr: all rejected", enr_call(written=0, quarantined={DTO: 5}), False,
     (3, {DTO: 5}, 5, 5)),
]


@pytest.mark.parametrize("label, call, is_gen, expected", LOSS_ROWS,
                         ids=[c[0] for c in LOSS_ROWS])
def test_call_loss_row(label, call, is_gen, expected):
    row = gen._call_loss_row(call, is_gen)  # pylint: disable=protected-access
    if expected is None:
        assert row is None, label
        return
    location, cause, lost, out_of = expected
    assert row == {"call_id": "c1", "question_type": "EX", "location": location,
                   "cause": cause, "lost": lost, "out_of": out_of}, label


def test_call_loss_row_failed_call_takes_precedence_over_quarantined():
    # a failed call carries quarantined=None; the call-level branch must run first,
    # or the worst loss would read as "nothing rejected" and drop out of the table
    row = gen._call_loss_row(gen_call(FailureMode.EMPTY_RESULT.value, generated=0),  # pylint: disable=protected-access
                             True)
    assert row is not None
    assert row["cause"] == FailureMode.EMPTY_RESULT.value


# =====================================================================================
# _strategy_stop_row: the receipt entry for a question type the circuit breaker stopped
# =====================================================================================
TRANSPORT = FailureMode.TRANSPORT.value
UNPARSEABLE = FailureMode.UNPARSEABLE.value
STOPPED = ["book_chapter_09.txt", "book_chapter_10.txt"]


def call(qtype, failure_mode=None, all_rejected=None):
    """A call entry dict with only the keys the helper reads."""
    return {"question_type": qtype, "failure_mode": failure_mode, "all_rejected": all_rejected}


def ok(qtype):
    return call(qtype, all_rejected=False)


def failed(qtype, mode=TRANSPORT):
    return call(qtype, failure_mode=mode)


def rejected(qtype):
    return call(qtype, all_rejected=True)


def stop_row(calls, qtype="EX"):
    return gen._strategy_stop_row(qtype, STOPPED, calls)  # pylint: disable=protected-access


def test_strategy_stop_row_systematic_streak():
    calls = [ok("EX")] + [failed("EX")] * gen.MAX_FAILURES
    stop = stop_row(calls)
    assert stop.chapters_not_attempted == STOPPED
    assert stop.failure_streak == {TRANSPORT: gen.MAX_FAILURES}
    assert stop.max_failures == gen.MAX_FAILURES


def test_strategy_stop_row_mixed_streak_labels_all_rejected():
    # an all-rejected call succeeded (no failure_mode) but saved nothing: its own label
    streak = [failed("EX"), failed("EX", UNPARSEABLE), rejected("EX"),
              failed("EX"), failed("EX", UNPARSEABLE)]
    assert len(streak) == gen.MAX_FAILURES, "scenario assumes the default limit"
    stop = stop_row([ok("EX")] + streak)
    assert stop.failure_streak == {TRANSPORT: 2, UNPARSEABLE: 2, "all_rejected": 1}


def test_strategy_stop_row_ignores_later_calls_of_other_types():
    # EX stops, then MCQ runs and appends after it: the file's last calls are MCQ's,
    # so the streak must be taken from EX's calls only
    calls = ([failed("EX")] * gen.MAX_FAILURES
             + [ok("MCQ"), failed("MCQ", UNPARSEABLE), ok("MCQ")])
    stop = stop_row(calls)
    assert stop.failure_streak == {TRANSPORT: gen.MAX_FAILURES}


def test_strategy_stop_row_too_short_streak_rejected_by_model():
    # fewer calls than the limit cannot be a real stop; the model's check catches it
    with pytest.raises(ValidationError):
        stop_row([failed("EX")] * (gen.MAX_FAILURES - 1))


def test_chapters_cell():
    assert gen._chapters_cell(["c1.txt"]) == "1 (c1.txt)"  # pylint: disable=protected-access
    assert gen._chapters_cell(["c1.txt", "c2.txt", "c3.txt"]) == "3 (c1.txt … c3.txt)"  # pylint: disable=protected-access
