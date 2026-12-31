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
| main(): exit code | SUCCESS / PARTIAL / FAILED -> 0 / 3 / 4; every status has a code    |
| main(): wiring    | arguments reach the flow; --trial reaches folders and run start;    |
|                   | order: folders -> run start -> flow                                 |

main() tests fake the folders, the run start and the flow: no files, no logging set-up.
Crash and Ctrl+C exit codes belong to run_cli and are tested with it.
"""
import sys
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
    dirs = {}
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
                            lambda run_id, output_dir, **_:
                                (dirs.__setitem__(GEN, output_dir), fakes[GEN](run_id, []))[1])
        monkeypatch.setattr(orch, "enrichment_pass",
                            lambda run_id, dto_list, configuration, output_dir, **_:
                                (dirs.__setitem__(configuration["llm_pass"], output_dir),
                                 fakes[configuration["llm_pass"]](run_id, dto_list))[1])
        return orch.run_question_pipeline(run_id="test_run", target_books=[Book.BOOK_3])

    return NS(run=run, calls=calls, dirs=dirs)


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
# Where each pass writes: decided by position (last pass → output/, others → checkpoints/)
# =====================================================================================
def test_last_pass_writes_to_output_earlier_passes_to_checkpoints(orch_env):
    orch_env.run()
    assert orch_env.dirs == {GEN: orch.CHECKPOINTS_DIR, LEX: orch.CHECKPOINTS_DIR,
                             SEM: orch.OUTPUT_DIR}


@pytest.mark.parametrize("total", [1, 2, 3, 5])
def test_write_dir_is_decided_by_position(total):
    run = orch.PipelineRun(run_id="r", target_books=[], target_chapters=None,
                           tasks_to_run=None, chapter_limit=None, batch_size=2,
                           runs_dir=Path("runs"), checkpoints_dir=Path("checkpoints"),
                           output_dir=Path("output"), manifests_dir=Path("manifests"))
    dirs = [run.write_dir(i, total) for i in range(total)]
    assert dirs == [Path("checkpoints")] * (total - 1) + [Path("output")]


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


# =====================================================================================
# main(): command line in, exit code out (folders, run start and flow faked)
# =====================================================================================
@pytest.fixture
def main_env(monkeypatch):
    """
    Runs the real main() with its three collaborators faked. Returns a namespace with:
      run(*args, status=...) -> exit code   (args as typed after the script name)
      calls: list of (step, what it received), in call order
    """
    calls = []
    fake_logs, fake_dirs = Path("fake/logs"), {"runs_dir": Path("fake/runs"),
                                               "checkpoints_dir": Path("fake/checkpoints"),
                                               "output_dir": Path("fake/output"),
                                               "manifests_dir": Path("fake/manifests")}

    def fake_resolve(is_trial):
        calls.append(("resolve_run_dirs", is_trial))
        return fake_logs, fake_dirs

    def fake_start(is_trial, logs_dir):
        calls.append(("start_run", (is_trial, logs_dir)))
        return "fake_run", fake_logs / "fake_run.log"

    def run(*args, status=OK):
        def fake_flow(**kwargs):
            calls.append(("flow", kwargs))
            return NS(status=status)
        monkeypatch.setattr(orch, "resolve_run_dirs", fake_resolve)
        monkeypatch.setattr(orch, "start_run", fake_start)
        monkeypatch.setattr(orch, "run_question_pipeline", fake_flow)
        monkeypatch.setattr(sys, "argv", ["run_question_pipeline.py", *args])
        return orch.main()

    return NS(run=run, calls=calls, logs=fake_logs, dirs=fake_dirs)


def step(env, name):
    return next(got for n, got in env.calls if n == name)


@pytest.mark.parametrize("status, code", [(OK, 0), (PART, 3), (FAIL, 4)])
def test_main_maps_run_status_to_exit_code(main_env, status, code):
    assert main_env.run("--books", "BOOK_3", status=status) == code


def test_every_status_has_an_exit_code():
    # a new PassStatus without an exit code would make main() crash with a KeyError
    assert set(orch.EXIT_CODE_BY_STATUS) == set(PassStatus)


def test_main_passes_arguments_to_the_flow(main_env):
    main_env.run("--books", "BOOK_3", "BOOK_7", "--chapters", "1", "5",
                 "--tasks", "FR_Generation", "--limit", "2", "--batch-size", "3")
    flow = step(main_env, "flow")
    assert flow["run_id"] == "fake_run"                          # the id start_run minted
    assert flow["target_books"] == [Book.BOOK_3, Book.BOOK_7]    # names -> Book members
    assert flow["target_chapters"] == [1, 5]
    assert flow["tasks_to_run"] == ["FR_Generation"]
    assert flow["chapter_limit"] == 2                            # --limit -> chapter_limit
    assert flow["batch_size"] == 3
    assert {k: flow[k] for k in main_env.dirs} == main_env.dirs  # **flow_dirs, unchanged


def test_main_defaults_when_only_books_given(main_env):
    main_env.run("--books", "BOOK_3")
    flow = step(main_env, "flow")
    assert flow["target_chapters"] is None and flow["tasks_to_run"] is None
    assert flow["chapter_limit"] is None and flow["batch_size"] == 1   # the decided default
    assert step(main_env, "resolve_run_dirs") is False           # real run unless --trial


def test_main_trial_reaches_folders_and_run_start_in_order(main_env):
    main_env.run("--books", "BOOK_3", "--trial")
    assert [name for name, _ in main_env.calls] == ["resolve_run_dirs", "start_run", "flow"]
    assert step(main_env, "resolve_run_dirs") is True
    assert step(main_env, "start_run") == (True, main_env.logs)  # the logs folder resolved

