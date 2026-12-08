"""
Tests for the question pipeline orchestrator (run_question_pipeline.py).

The orchestrator's job is wiring: call the passes in order, hand each one the previous
pass's questions, stop when a pass returns none, and combine the results. The passes
themselves are tested in their own modules, so here they are replaced by fakes that
record what they were called with and return a prepared PassResult. No API calls,
no files: only the wiring is under test.

Covered:
| Area              | Scenarios                                                           |
|-------------------|---------------------------------------------------------------------|
| Flow: full chain  | all passes succeed (order, handoff, one run id, final output only)  |
| Flow: statuses    | generation / lex / semantic PARTIAL -> run PARTIAL                  |
| Flow: stopped     | generation / lex returns nothing -> later passes skipped, FAILED     |
| Flow: last pass   | semantic returns nothing -> FAILED, nothing returned                |
| Flow: exception   | a pass raises -> reaches the caller, later passes not called        |
| Summary text      | full run; stopped chain (skipped passes and their cause)            |

Not covered: main() (CLI, exit codes): tested with main() in its own commit.
"""
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

import scripts.pipelines.generate_questions.run_question_pipeline as orch
from scripts.pipelines.generate_questions.generate_questions import PassResult
from core.constants import Book
from core.telemetry import PassStatus

GEN, LEX, SEM = orch.GEN_PASS_NAME, orch.LEX_PASS_NAME, orch.SEMANTIC_PASS_NAME
OK, PART, FAIL = PassStatus.SUCCESS, PassStatus.PARTIAL, PassStatus.FAILED

# stand-in questions: plain strings are enough, the orchestrator never looks inside them
GEN_OUT, LEX_OUT, SEM_OUT = ["g1", "g2", "g3"], ["l1", "l2", "l3"], ["s1", "s2", "s3"]


def outcome(status, questions):
    """What a fake pass should return: its status and its questions."""
    return NS(status=status, questions=questions)


@pytest.fixture
def orch_env(monkeypatch, prefect_backend):  # pylint: disable=unused-argument
    """
    Runs the real orchestrator flow with fake passes. Returns a namespace with:
      run(gen=..., lex=..., sem=...) -> PipelineResult   (each an outcome(), or an exception)
      calls: list of (pass name, run_id, questions received), in call order
    """
    calls = []

    def fake(name, spec):
        def run(run_id, questions):
            calls.append((name, run_id, list(questions)))
            if isinstance(spec, Exception):
                raise spec
            return PassResult(llm_pass=name, status=spec.status, questions=spec.questions,
                              receipt_path=Path(f"{run_id}_{name}_receipt.json"))
        return run

    def run(gen=outcome(OK, GEN_OUT), lex=outcome(OK, LEX_OUT), sem=outcome(OK, SEM_OUT)):
        fakes = {GEN: fake(GEN, gen), LEX: fake(LEX, lex), SEM: fake(SEM, sem)}
        monkeypatch.setattr(orch, "generation_pass",
                            lambda run_id, **_: fakes[GEN](run_id, []))
        monkeypatch.setattr(orch, "enrichment_pass",
                            lambda run_id, dto_list, configuration, **_:
                            fakes[configuration["llm_pass"]](run_id, dto_list))
        return orch.run_question_pipeline(run_id="test_run", target_books=[Book.BOOK_3])

    return NS(run=run, calls=calls)


def called(env):
    return [name for name, _, _ in env.calls]


def received(env, name):
    return next(q for n, _, q in env.calls if n == name)


# =====================================================================================
# The full chain: the shape every other case is a variation of
# =====================================================================================
def test_all_passes_succeed(orch_env):
    result = orch_env.run()
    assert result.status is OK
    assert list(result.questions) == SEM_OUT              # only the final pass's output
    assert called(orch_env) == [GEN, LEX, SEM]            # in order, once each
    assert received(orch_env, LEX) == GEN_OUT             # lex got generation's output
    assert received(orch_env, SEM) == LEX_OUT             # semantic got lex's, not generation's
    assert {run_id for _, run_id, _ in orch_env.calls} == {"test_run"}   # one run id
    assert [p.status for p in result.passes] == [OK, OK, OK]
    assert result.skipped == []


# =====================================================================================
# Every pass ran, one fell short: the run is PARTIAL, the final output still goes forward
# =====================================================================================
@pytest.mark.parametrize("partial", [GEN, LEX, SEM])
def test_one_pass_partial_makes_the_run_partial(orch_env, partial):
    specs = {GEN: outcome(OK, GEN_OUT), LEX: outcome(OK, LEX_OUT), SEM: outcome(OK, SEM_OUT)}
    specs[partial] = outcome(PART, specs[partial].questions[:2])    # some questions lost
    result = orch_env.run(gen=specs[GEN], lex=specs[LEX], sem=specs[SEM])
    assert result.status is PART
    assert called(orch_env) == [GEN, LEX, SEM]
    assert list(result.questions) == specs[SEM].questions
    assert result.skipped == []


# =====================================================================================
# A pass returned nothing: the chain stops, the run is FAILED, nothing goes forward
# =====================================================================================
@pytest.mark.parametrize("empty, ran, skipped", [
    (GEN, [GEN], [LEX, SEM]),
    (LEX, [GEN, LEX], [SEM]),
    (SEM, [GEN, LEX, SEM], []),          # last pass: nothing to skip, still nothing out
], ids=["generation empty", "lex empty", "semantic empty"])
def test_empty_pass_stops_the_chain(orch_env, empty, ran, skipped):
    specs = {GEN: outcome(OK, GEN_OUT), LEX: outcome(OK, LEX_OUT), SEM: outcome(OK, SEM_OUT)}
    specs[empty] = outcome(FAIL, [])
    result = orch_env.run(gen=specs[GEN], lex=specs[LEX], sem=specs[SEM])
    assert result.status is FAIL                          # the empty pass's FAILED counts
    assert list(result.questions) == []                   # never an earlier pass's output
    assert called(orch_env) == ran                        # skipped passes are not called
    assert result.skipped == skipped
    assert [p.llm_pass for p in result.passes] == ran


def test_pass_exception_reaches_the_caller(orch_env):
    with pytest.raises(RuntimeError, match="lex blew up"):
        orch_env.run(lex=RuntimeError("lex blew up"))
    assert called(orch_env) == [GEN, LEX]                 # semantic never called


# =====================================================================================
# The summary text (pure helper)
# =====================================================================================
def pass_result(name, status, n):
    return PassResult(llm_pass=name, status=status, questions=["q"] * n,
                      receipt_path=Path("r.json"))


def test_summary_full_run():
    text = orch.format_run_summary(
        "run1", PART, [pass_result(GEN, OK, 230), pass_result(LEX, PART, 214),
                       pass_result(SEM, OK, 214)], skipped=[])
    lines = text.splitlines()
    assert lines[0] == "🏁 Run run1: PARTIAL, 214 questions ready for validation"
    assert lines[1].split() == [GEN, "SUCCESS", "230", "questions"]
    assert lines[2].split() == [LEX, "PARTIAL", "214", "questions"]
    assert len(lines) == 4


def test_summary_stopped_chain_names_the_cause():
    text = orch.format_run_summary(
        "run1", FAIL, [pass_result(GEN, FAIL, 0)], skipped=[LEX, SEM])
    lines = text.splitlines()
    assert lines[0] == "🏁 Run run1: FAILED, 0 questions ready for validation"
    assert lines[2].split() == [LEX, "skipped", "(no", "questions", "from", f"{GEN})"]
    assert lines[3].split()[0] == SEM
