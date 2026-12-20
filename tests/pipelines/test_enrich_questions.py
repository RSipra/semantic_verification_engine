"""
Tests for scripts/pipelines/generate_questions/enrich_questions.py (lexical pass).

- helpers: chunk_by_type, serialize_dtos_to_json, prepare_enrichment_prompt, convert_to_dto
- the flow: happy path and every failure branch, with the API faked

Flow tests run the REAL `enrichment_pass` with the API boundary replaced (no API key,
no token counting, no pacing sleeps, make_api_call returning a crafted response). Inputs
are invented DraftQuestion records, not trial files, so no corpus text is involved and
nothing depends on an earlier run. All artifacts go to tmp_path.

Replaces scratchpad_newsdk.py section 5 (A-G) and the convert_to_dto checks in scratchpad.py.
"""
# pylint: disable=missing-function-docstring   # test names describe the check
# pylint: disable=redefined-outer-name          # pytest fixtures are passed by name
import json
import time as _real_time
from types import SimpleNamespace as NS

import pytest

import scripts.pipelines.generate_questions.enrich_questions as enr
from core.telemetry import FailureMode, PassStatus, QuarantineEntry

CONFIG = enr.lex_config
LLM_PASS = CONFIG["llm_pass"]
N = 3                                   # records per test batch (one call: below CHUNK_SIZE)

# Fields the lexical pass adds, with invented values. Checked against the config below.
LEX_FIELDS = {
    "answer_variations": ["Blue", "blue"],
    "hint_1": "Invented hint one.",
    "hint_2": "Invented hint two.",
    "hint_3": "Invented hint three.",
    "explanation": "Invented explanation: the invented test door was painted blue.",
}


def make_draft(n: int):
    """One input DTO for the lexical pass (a generated question), invented text."""
    return CONFIG["input_dto"](
        question_type="FR",
        question=f"What colour is invented test door {n}?",
        answer="Blue",
        mcq_options=None,
        llm_predicted_category="Character Detail",
        llm_predicted_difficulty="Medium",
        source_reference="Prisoner Of Azkaban Chapter 01",
        source_quote=f"Invented test door {n} was painted blue.",
        syn_id=f"test_run_batch_call_{n}",
        question_source="synthetic",
        generation_model="test-model",
        timestamp="2026-11-28T12:00:00+00:00",
        generation_prompt_version="FR_test",
        generation_pipeline_id="pipe_q_gen_test",
        generation_strategy_version="generation_strategy_test",
    )


@pytest.fixture
def batch():
    return [make_draft(n) for n in range(1, N + 1)]


def good_records(batch):
    """What a correct LLM response parses to: one record per sent question."""
    return [{"question_id": d.syn_id, **LEX_FIELDS} for d in batch]


def test_lex_fields_match_config():
    # the fake response must carry exactly the fields the pass reads; if this fails,
    # update LEX_FIELDS to match lex_config["enrichment_fields"]
    assert set(LEX_FIELDS) == set(CONFIG["enrichment_fields"])


# =====================================================================================
# helpers
# =====================================================================================
def test_chunk_by_type_groups_and_splits(batch):
    chunks = enr.chunk_by_type(batch, chunk_size=2)
    assert [(qtype, idx, len(b)) for qtype, idx, b in chunks] == [("FR", 0, 2), ("FR", 1, 1)]


def test_serialize_renames_id_and_keeps_only_prompt_fields(batch):
    payload = json.loads(enr.serialize_dtos_to_json(batch, enr.CORE_PROMPT_FIELDS))
    assert [q["question_id"] for q in payload] == [d.syn_id for d in batch]
    expected_keys = (enr.CORE_PROMPT_FIELDS - {"syn_id"}) | {"question_id"}
    assert all(set(q) == expected_keys for q in payload)


def test_prepare_prompt_injects_batch(tmp_path):
    template = tmp_path / "t.txt"
    template.write_text("Enrich these: {question_batch}", encoding="utf-8")
    assert enr.prepare_enrichment_prompt("[1, 2]", template) == "Enrich these: [1, 2]"


@pytest.mark.parametrize("text, match", [
    ("   \n", "empty"),
    ("No placeholder here", "question_batch"),
], ids=["empty template", "missing placeholder"])
def test_prepare_prompt_rejects_bad_template(tmp_path, text, match):
    template = tmp_path / "t.txt"
    template.write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match=match):
        enr.prepare_enrichment_prompt("[]", template)


def run_convert(batch, records):
    return enr.convert_to_dto(records, batch, CONFIG, run_id="test_run", llm_pass=LLM_PASS,
                              call_id="FR_batch0", finish_reason="STOP")


def test_convert_builds_output_dtos(batch):
    results, quarantine = run_convert(batch, good_records(batch))
    assert quarantine == []
    assert [r.syn_id for r in results] == [d.syn_id for d in batch]
    for r in results:
        assert r.hint_1 == LEX_FIELDS["hint_1"]
        assert getattr(r, CONFIG["enrichment_prompt_version_field_name"]) == CONFIG["prompt_id"]


def test_convert_takes_core_fields_from_source_not_response(batch):
    records = good_records(batch)
    records[0]["question"] = "A question the LLM rewrote"   # not an enrichment field: ignored
    results, _ = run_convert(batch, records)
    assert results[0].question == batch[0].question


def test_convert_quarantines_one_bad_record_keeps_the_rest(batch):
    records = good_records(batch)
    broken_id = records[1]["question_id"]
    del records[1]["hint_1"]
    results, quarantine = run_convert(batch, records)

    assert len(results) == N - 1
    assert broken_id not in {r.syn_id for r in results}
    assert len(quarantine) == 1
    entry = quarantine[0]
    assert entry.failure_mode is FailureMode.DTO_CONSTRUCTION
    assert entry.record_ids == [broken_id]
    assert isinstance(entry.raw_record, dict)               # the failing record, as sent back
    assert "hint_1" not in entry.raw_record
    assert entry.raw_record_truncated is False
    assert "hint_1" in entry.error                          # the error names the missing field
    assert entry.model_dump(mode="json")["failure_mode"] == FailureMode.DTO_CONSTRUCTION.value


def test_write_jsonl_checkpoint_appends(tmp_path, batch):
    out = tmp_path / "pass.jsonl"
    enr.write_jsonl_checkpoint(batch[:1], out)
    enr.write_jsonl_checkpoint(batch[1:2], out)
    assert len(out.read_text(encoding="utf-8").splitlines()) == 2

# =====================================================================================
# The flow, with the API faked
# =====================================================================================
class _NoSleepTime:
    """Stand-in for `time` inside the enrichment module ONLY: sleep is a no-op."""
    def __getattr__(self, name):
        return getattr(_real_time, name)

    def sleep(self, *_):
        pass


@pytest.fixture
def enr_env(tmp_path, monkeypatch, prefect_backend):  # pylint: disable=unused-argument
    """
    Offline enrichment flow. Returns a namespace with:
      run(fake_call, dtos) -> NS(dtos, status, quarantine, actuals, calls)
    The quarantine is read from its file (the flow no longer returns it).
    """
    runs_dir, output_dir = tmp_path / "runs", tmp_path / "output"
    runs_dir.mkdir()
    output_dir.mkdir()

    monkeypatch.setattr(enr, "configure_api", lambda *a, **k: None)         # no API key needed
    monkeypatch.setattr(enr, "measure_template_tokens", lambda *a, **k: 0)  # no count_tokens call
    monkeypatch.setattr(enr, "time", _NoSleepTime())                         # no RPM pacing
    # the report shows the output folder relative to PROJECT_ROOT; tmp_path is outside the
    # repo, so point PROJECT_ROOT at tmp_path for the test (restored afterwards)
    monkeypatch.setattr(enr.nb_cfg, "PROJECT_ROOT", tmp_path)

    def read_jsonl(path):
        if not path.exists():
            return []
        return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]

    def run(fake_call, dtos, configuration=CONFIG):
        monkeypatch.setattr(enr, "make_api_call", fake_call)
        run_id = "test_enrich"
        result = enr.enrichment_pass(
            run_id=run_id, dto_list=dtos, configuration=configuration,
            runs_dir=runs_dir, output_dir=output_dir)
        llm_pass = configuration["llm_pass"]
        receipt_path = runs_dir / f"{run_id}_{llm_pass}_receipt.json"
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        # the PassResult envelope agrees with what the pass wrote
        assert result.llm_pass == llm_pass
        assert result.receipt_path == receipt_path
        assert receipt["status"] == result.status.value
        quarantine = [QuarantineEntry.model_validate(e)
                      for e in read_jsonl(runs_dir / f"{run_id}_{llm_pass}_quarantine.jsonl")]
        return NS(dtos=list(result.questions), status=result.status, quarantine=quarantine,
                  actuals=receipt["actuals"], calls=read_jsonl(runs_dir / receipt["calls_file"]),
                  files=sorted(output_dir.glob("*.jsonl")))

    return NS(run=run)


def returns(response):
    """A fake make_api_call that always returns `response`."""
    return lambda *a, **k: response


def raise_transport(*a, **k):
    raise RuntimeError("simulated transport failure")


# --- success paths -----------------------------------------------------------------
@pytest.mark.parametrize("wrap", [
    lambda text: text,                                   # plain JSON
    lambda text: f"```json\n{text}\n```",                # fenced: rescued by the parser (E)
], ids=["plain", "fenced"])
def test_flow_happy_path(enr_env, fake, batch, wrap):
    text = wrap(json.dumps(good_records(batch)))
    result = enr_env.run(returns(fake.text_response(text)), batch)
    assert len(result.dtos) == N
    assert result.status is PassStatus.SUCCESS          # every question came back
    assert result.quarantine == []
    assert result.actuals["records_sent"] == N
    assert result.actuals["records_written"] == N
    assert result.actuals["record_accounting_consistent"] is True
    assert result.actuals["calls_needing_attention"] == []
    assert result.actuals["strategy_stops"] is None    # no circuit breaker in enrichment


def test_flow_one_record_rejected(enr_env, fake, batch):   # (C)
    records = good_records(batch)
    del records[1]["hint_1"]
    result = enr_env.run(returns(fake.text_response(json.dumps(records))), batch)
    assert len(result.dtos) == N - 1
    assert result.status is PassStatus.PARTIAL          # one question lost: a shortfall
    assert len(result.quarantine) == 1
    assert result.quarantine[0].failure_mode is FailureMode.DTO_CONSTRUCTION
    assert result.actuals["records_rejected"] == 1
    assert result.calls[0]["quarantined"] == {FailureMode.DTO_CONSTRUCTION.value: 1}
    [row] = result.actuals["calls_needing_attention"]
    assert row["location"] == result.calls[0]["chunk_index"]
    assert (row["cause"], row["lost"], row["out_of"]) == (
        {FailureMode.DTO_CONSTRUCTION.value: 1}, 1, N)


def test_flow_appends_every_batch_to_one_file(enr_env, fake, batch, monkeypatch):
    """Two chunks write to the same file; the second must not overwrite the first."""
    monkeypatch.setattr(enr, "CHUNK_SIZE", 2)
    chunks = iter([batch[:2], batch[2:]])
    result = enr_env.run(lambda *a, **k: fake.text_response(json.dumps(good_records(next(chunks)))),
                         batch)
    assert [p.name for p in result.files] == [f"test_enrich_{CONFIG['llm_pass']}_questions.jsonl"]
    lines = result.files[0].read_text(encoding="utf-8").splitlines()
    assert len(lines) == len(batch) == result.actuals["records_written"]


# --- call-level failures: the whole batch is lost ------------------------------------
def missing_one(batch):
    records = good_records(batch)
    records.pop(1)
    return records


def without_question_id(batch):
    records = good_records(batch)
    records[1].pop("question_id")
    return records


CALL_LEVEL = [
    # (id, make_api_call builder (takes `fake`, `batch`), mode, error must contain)
    ("transport", lambda f, b: raise_transport, FailureMode.TRANSPORT, "simulated"),
    ("no_candidates",
     lambda f, b: returns(f.resp([], None, prompt_feedback="block_reason: SAFETY")),
     FailureMode.NO_CANDIDATES, "SAFETY"),
    ("unparseable: not JSON", lambda f, b: returns(f.text_response("not json")),
     FailureMode.UNPARSEABLE, ""),
    ("unparseable: single object (F)",                      # wrong shape
     lambda f, b: returns(f.text_response(json.dumps({"question_id": "q1", "hint_1": "a"}))),
     FailureMode.UNPARSEABLE, "expected a JSON array"),
    ("unparseable: inner list not taken as records (G)",
     lambda f, b: returns(f.text_response(json.dumps(
         {"question_id": "q1", "answer_variations": ["47", "Forty-seven"]}))),
     FailureMode.UNPARSEABLE, "expected a JSON array"),
    ("empty result (D)", lambda f, b: returns(f.text_response("[]")),
     FailureMode.EMPTY_RESULT, "zero records"),
    ("id mismatch: one id missing (A)",
     lambda f, b: returns(f.text_response(json.dumps(missing_one(b)))),
     FailureMode.ID_MISMATCH, "unexpected: []"),
    ("id mismatch: record without question_id (B)",
     lambda f, b: returns(f.text_response(json.dumps(without_question_id(b)))),
     FailureMode.ID_MISMATCH, "None"),
]


@pytest.mark.parametrize("label, build, mode, error_part", CALL_LEVEL,
                         ids=[c[0] for c in CALL_LEVEL])
def test_flow_call_level_failure(enr_env, fake, batch, label, build, mode, error_part):
    result = enr_env.run(build(fake, batch), batch)
    assert result.dtos == [], label
    assert result.status is PassStatus.FAILED           # nothing came back
    assert len(result.quarantine) == 1                  # one entry covers the whole batch
    entry = result.quarantine[0]
    assert entry.failure_mode is mode
    assert entry.record_ids == [d.syn_id for d in batch]
    assert error_part in entry.error
    assert result.actuals["failed_calls"] == {mode.value: 1}
    assert result.actuals["batch_loss_count"] == N      # every sent record lost with the call
    assert result.actuals["record_accounting_consistent"] is True
    assert result.calls[0]["failure_mode"] == mode.value
    [row] = result.actuals["calls_needing_attention"]     # the whole batch, as a count
    assert (row["cause"], row["lost"], row["out_of"]) == (mode.value, N, N)


# =====================================================================================
# Semantic pass: chained onto the lexical pass's output
# =====================================================================================
SEMANTIC = enr.semantic_config

# Fields the semantic pass adds, with invented values. Checked against the config below.
SEM_FIELDS = {
    "semantic_entity_refs": ["Invented Test Door"],
    "semantic_lore_concepts": ["Invented colour lore"],
}


def test_semantic_fields_match_config():
    assert set(SEM_FIELDS) == set(SEMANTIC["enrichment_fields"])


@pytest.fixture
def lex_dtos(batch):
    """The lexical pass's output for `batch`: the semantic pass's input."""
    results, quarantine = run_convert(batch, good_records(batch))
    assert quarantine == []
    return results


def semantic_records(dtos):
    return [{"question_id": d.syn_id, **SEM_FIELDS} for d in dtos]


def test_semantic_convert_keeps_lexical_fields(lex_dtos):
    results, quarantine = enr.convert_to_dto(
        semantic_records(lex_dtos), lex_dtos, SEMANTIC, run_id="test_run",
        llm_pass=SEMANTIC["llm_pass"], call_id="FR_batch0", finish_reason="STOP")
    assert quarantine == []
    assert len(results) == N
    for r in results:
        assert isinstance(r, SEMANTIC["output_dto"]["FR"])
        assert r.semantic_entity_refs == SEM_FIELDS["semantic_entity_refs"]
        assert r.hint_1 == LEX_FIELDS["hint_1"]                     # carried from pass 1
        assert r.lex_enrich_prompt_version == CONFIG["prompt_id"]   # pass 1's version kept
        assert r.semantic_enrich_prompt_version == SEMANTIC["prompt_id"]


def test_flow_semantic_happy_path(enr_env, fake, lex_dtos):
    response = fake.text_response(json.dumps(semantic_records(lex_dtos)))
    result = enr_env.run(returns(response), lex_dtos, configuration=SEMANTIC)
    assert len(result.dtos) == N
    assert result.status is PassStatus.SUCCESS
    assert result.quarantine == []
    assert result.actuals["records_written"] == N
    assert result.actuals["record_accounting_consistent"] is True


def test_flow_semantic_rejects_lexical_pass_input(enr_env, fake, batch):
    # the semantic pass takes the lexical pass's output; raw drafts are refused up front
    with pytest.raises(TypeError, match="instances of"):
        enr_env.run(returns(fake.text_response("[]")), batch, configuration=SEMANTIC)


def test_flow_partial_when_one_batch_fails(enr_env, fake, batch, monkeypatch):
    # two chunks (2 + 1 questions): the first call fails, the second succeeds, so some
    # questions are lost in a failed batch rather than rejected: still a shortfall
    monkeypatch.setattr(enr, "CHUNK_SIZE", 2)
    calls = {"n": 0}

    def first_call_fails(*a, **k):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("simulated transport failure")
        return fake.text_response(json.dumps(good_records(batch[2:])))

    result = enr_env.run(first_call_fails, batch)
    assert len(result.dtos) == 1
    assert result.status is PassStatus.PARTIAL
    assert result.actuals["batch_loss_count"] == 2
