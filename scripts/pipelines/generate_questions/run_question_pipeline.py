"""
Project: SVE (ref implementation: Harry Potter Trivia)
Automated Question Generation Pipeline using PREFECT: Main Orchestrator
===================================================================================

This module orchestrates the end-to-end flow of generating trivia questions and enriching
them with multiple LLM passes.

RUN (from the repo root), against a dedicated Prefect server:
    1. Terminal 1, leave running:   prefect server start        (UI: http://127.0.0.1:4200)
    2. Terminal 2, this session:    export PREFECT_API_URL=http://127.0.0.1:4200/api
    3. Terminal 2:
    python -m scripts.pipelines.generate_questions.run_question_pipeline --books BOOK_3; echo "exit: $?"
    Check the startup lines: "Starting temporary server" means step 2 was missed.
    Why: run history persists in the UI, and Ctrl+C exits 130. Under the temporary
    server, Ctrl+C also stops the server and the run exits 1.

    Exit code: read it on the same line (; echo "exit: $?"); a later command overwrites $?.

EXIT CODES (also shown by --help; defined in generate_questions.EXIT_CODES_HELP):
    0 SUCCESS · 1 crash · 2 bad arguments · 3 PARTIAL · 4 FAILED · 130 Ctrl+C
    Anything but 0 means "stop and look": PARTIAL and FAILED wait for a person
    (move to validation, halt, or re-run).

OUTPUT: each pass writes one file per run; the last pass to data/08_generated/output/,
    earlier passes to checkpoints/ (decided by position, see PipelineRun.write_dir). A
    person promotes a reviewed run into bronze/ with scripts/pipelines/promote_bronze.py.
    Layout and policy: data/README.md.

MODES (TODO later): generation-only / enrichment-only become slices of steps();
    a slice starting mid-chain needs its first input loaded from a previous run's files.

"""

from dataclasses import dataclass
from pathlib import Path
import argparse
from collections.abc import Sequence, Callable
from typing import List, Optional

from prefect import flow, get_run_logger

from core.constants import Book
from core.models import DraftQuestion
from core.telemetry import PassStatus
from scripts.pipelines.generate_questions.prompts.pipeline_config import ENRICHMENT_STRATEGY, DEFAULT_BATCH_SIZE
from scripts.pipelines.generate_questions.generate_questions import (CHECKPOINTS_DIR, PassResult,
                                                                     generation_pass,
                                                                     RUNS_DIR, OUTPUT_DIR, MANIFESTS_DIR,
                                                                     LLM_PASS_GEN,
                                                                     add_generation_args,
                                                                     resolve_run_dirs,
                                                                     run_cli,
                                                                     start_run,
                                                                     EXIT_CODE_BY_STATUS,
                                                                     EXIT_CODES_HELP,
                                                                     )
from scripts.pipelines.generate_questions.enrich_questions import enrichment_pass

## Constants

GEN_PASS_NAME = LLM_PASS_GEN
LEX_CONFIG = ENRICHMENT_STRATEGY["lex_enrichment"]
SEMANTIC_CONFIG = ENRICHMENT_STRATEGY["semantic_enrichment"]
LEX_PASS_NAME = LEX_CONFIG["llm_pass"]
SEMANTIC_PASS_NAME = SEMANTIC_CONFIG["llm_pass"]

SEVERITY = (PassStatus.SUCCESS, PassStatus.PARTIAL, PassStatus.FAILED)


## Dataclasses and Helpers

# shared shape of the dispatch table (standard definition for all passes)
Step = Callable[[Sequence[DraftQuestion], Path], PassResult]

@dataclass(frozen=True)
class PipelineRun:
    """
    One run of the question pipeline: its settings, and how to run each pass with them.

    Design (a dispatch table): the flow runs every pass the same way, in one loop,
    so the rule "stop when a pass returns no questions" lives in one place. That
    needs every pass callable with the same shape, step(questions, output_dir) -> PassResult,
    but the passes take different arguments (generation: books, chapters, tasks;
    enrichment: a question list and a configuration). Each method below adapts one
    pass to the shared shape, reading this run's settings from `self`. `steps()`
    returns them in order as (name, bound method) pairs: a bound method already
    knows its `self`, so calling `step(questions, output_dir)` uses this run's id and settings.
    The output folder is passed in by the flow, not read from `self`: only
    the flow knows a pass's position (see write_dir).

    Alternatives considered:
      - one dispatcher function with if/elif on the pass name: works, but picks the
        pass by string match (a typo only fails at runtime) and gathers every
        pass's call signature in one function;
      - closures defined inside the flow: same idea, but the values they use are
        captured invisibly rather than read from named fields;
      - a decorator: applied once at import time, when no run exists yet, so it
        cannot hold this run's id, books or folders.

    To add a pass (e.g. claim decomposition): add a method with the same shape and
    an entry in `steps()`; the flow's loop needs no change.

    Frozen: a run's settings don't change once it starts.

    Note: run_lex and run_semantic differ only in their configuration; if a third
    enrichment-style pass is added, merge them into one method (functools.partial).
    """
    run_id: str
    target_books: list[Book]
    target_chapters: list[int] | None
    tasks_to_run: list[str] | None
    chapter_limit: int | None
    batch_size: int
    runs_dir: Path
    checkpoints_dir: Path
    output_dir: Path
    manifests_dir: Path

    # Each pass's adapter method: takes the same shape, returns a PassResult.
    def run_generation(self, questions: Sequence[DraftQuestion], output_dir: Path) -> PassResult:
        """ Run the generation pass with this run's settings. Ignores `questions`."""
        return generation_pass(run_id=self.run_id,
                               target_books=self.target_books,
                               target_chapters=self.target_chapters,
                               tasks_to_run=self.tasks_to_run,
                               chapter_limit=self.chapter_limit,
                               batch_size=self.batch_size,
                               runs_dir=self.runs_dir,
                               output_dir=output_dir,
                               manifests_dir=self.manifests_dir)

    def run_lex(self, questions: Sequence[DraftQuestion], output_dir: Path) -> PassResult:
        """Lexical enrichment: expects generation's DraftQuestions; returns LexDraftQuestions."""
        return enrichment_pass(run_id=self.run_id,
                               dto_list=questions,
                               configuration=LEX_CONFIG,
                               runs_dir=self.runs_dir,
                               output_dir=output_dir)

    def run_semantic(self, questions: Sequence[DraftQuestion], output_dir: Path) -> PassResult:
        """Semantic enrichment: expects lex's LexDraftQuestions (the pass rejects plain drafts);
        returns BronzeStandard / BronzeMCQ."""
        return enrichment_pass(run_id=self.run_id,
                               dto_list=questions,
                               configuration=SEMANTIC_CONFIG,
                               runs_dir=self.runs_dir,
                               output_dir=output_dir)

    # common interface for the flow's loop: each pass is a (name, step) pair,
    # step(questions, output_dir) -> PassResult
    def steps(self) -> list[tuple[str, Step]]:
        """The passes in run order, each callable as step(questions, output_dir) -> PassResult."""
        return [(GEN_PASS_NAME, self.run_generation),
                (LEX_PASS_NAME, self.run_lex),
                (SEMANTIC_PASS_NAME, self.run_semantic)]

    def write_dir(self, position: int, total: int) -> Path:
        """
        Return the folder a pass writes its questions to.

        The last pass's output is the run's finished result, so it goes to output/,
        where it waits for review and promotion. Every earlier pass is an
        intermediate step, so it goes to checkpoints/.

        The choice depends only on the pass's place in the chain (not its name),
        so adding, removing or reordering passes needs no change here.

        Args:
            position: the pass's index in steps(), counting from 0.
            total: the number of passes in steps().

        Returns:
            output_dir for the last pass, checkpoints_dir for every other pass.
        """
        return self.output_dir if position == total - 1 else self.checkpoints_dir


@dataclass(frozen=True)
class PipelineResult:
    """What a run of the question pipeline produced: the run's status, what can go
    forward to validation, and each pass's own result."""
    status: PassStatus                   # worst of the passes (FAILED if nothing came out)
    questions: Sequence[DraftQuestion]   # the final pass's output only; [] if the chain stopped
    passes: list[PassResult]             # passes that ran, in order (for the summary and tests)
    skipped: list[str]                   # names of passes that never ran


def format_run_summary(run_id: str, run_status: PassStatus,
                       results: list[PassResult], skipped: list[str]) -> str:
    """
    The end-of-run summary: run status and questions ready, one line per pass
    (status and questions out), skipped passes with their cause.
    """
    # check if there are results: the final pass's output, or nothing if the chain stopped early
    ready = 0 if skipped or not results else len(results[-1].questions)

    lines = [f"🏁 Run {run_id}: {run_status.value}, {ready} questions ready for validation"]

    # one line per pass that ran, in order: the count drops where questions were lost
    # with padding for alignment (the pass name is a fixed width, the status is left-aligned)
    for r in results:
        lines.append(f"   {r.llm_pass:<20} {r.status.value:<8} {len(r.questions):>5} questions")

    # passes that never ran: the cause is the last pass that did run (it returned nothing)
    for name in skipped:
        lines.append(f"   {name:<20} skipped (no questions from {results[-1].llm_pass})")

    return "\n".join(lines)

## Orchestrator

@flow(name="Question Pipeline")
def run_question_pipeline(run_id: str,
                          target_books: List[Book],
                          target_chapters: Optional[List[int]] = None,
                          tasks_to_run: Optional[List[str]] = None,
                          chapter_limit: Optional[int] = None,
                          batch_size: int = DEFAULT_BATCH_SIZE,
                          runs_dir: Path = RUNS_DIR,
                          checkpoints_dir: Path = CHECKPOINTS_DIR,
                          output_dir: Path = OUTPUT_DIR,
                          manifests_dir: Path = MANIFESTS_DIR) -> PipelineResult:
    """
    Run the question pipeline: generation -> lexical -> semantic enrichment, as one run.
    Each pass gets the previous pass's questions; a pass that returns none stops the chain.
    Returns a PipelineResult: the run status (worst of the passes that ran), the final
    pass's questions ([] if the chain stopped), each pass's result, and the passes skipped.

    """
    # 1. Initialize the run
    run = PipelineRun(run_id=run_id,
                       target_books=target_books,
                       target_chapters=target_chapters,
                       tasks_to_run=tasks_to_run,
                       chapter_limit=chapter_limit,
                       batch_size=batch_size,
                       runs_dir=runs_dir,
                       checkpoints_dir=checkpoints_dir,
                       output_dir=output_dir,
                       manifests_dir=manifests_dir)
    #   setup the flow logger
    logger = get_run_logger()
    logger.info("🚀 Starting question pipeline: %s", run.run_id)
    #   create the pass dispatch table (list of (pass name, pass flow ) tuples)
    steps = run.steps()
    questions = []
    results = []  # collect each pass's result from each step

    # 2. Loop through the LLM passes in order
    for position, (name, step) in enumerate(steps):
        result = step(questions,  run.write_dir(position, len(steps)))
        results.append(result)
        if not result.questions:
            logger.warning("No questions from %s: skipping the remaining passes", name)
            break
        questions = result.questions  # pass the output to the next step

    # 3. Run status: worst of the passes that ran, including the one that stopped the chain
    run_status = max((r.status for r in results), key=SEVERITY.index)

    # 4. ID Passes that never ran and what can go forward (nothing if the chain stopped)
    pass_names = [name for name, _ in steps]
    skipped = pass_names[len(results):]
    final_questions = [] if skipped else results[-1].questions

    # 5. Summary log of the run:
    summary = format_run_summary(run_id, run_status, results, skipped)

    # 6. Log the summary at the appropriate level
    log_at_level = {
        PassStatus.SUCCESS: logger.info,       # carry on
        PassStatus.PARTIAL: logger.warning,    # needs a person to decide
        PassStatus.FAILED:  logger.error,      # nothing to validate
    }[run_status]
    log_at_level("%s", summary)

    return PipelineResult(status=run_status,
                          questions=final_questions,
                          passes=results,
                          skipped=skipped)


def main() -> int:
    """
    CLI entry point: run the full question pipeline once.

    Steps: parse arguments → resolve folders (trial or real, checked once) →
    start the run (run id, file logging) → run the flow → map the run status
    to an exit code. Exceptions and Ctrl+C are handled by run_cli, not here.

    Returns:
        Exit code from EXIT_CODE_BY_STATUS: 0 SUCCESS, 3 PARTIAL, 4 FAILED.

    Usage:
        python -m scripts.pipelines.generate_questions.run_question_pipeline \\
            --books BOOK_3 --tasks FR_Generation --limit 2 --trial
    """

    # 1. Setup the Argument Parser
    parser = argparse.ArgumentParser(
        description="Run full Question Pipeline (generation > lex enrichment > semantic enrichment)",
        epilog=EXIT_CODES_HELP,
        formatter_class=argparse.RawDescriptionHelpFormatter)  # format helper display

    # 2. Add parser arguments
    # 2.1. Common generation arguments (task, book, chapter, batch size) helper: add_generation_args
    add_generation_args(parser)
    # 2.2 Trial mode argument: write to disposable tree instead of the real dirs
    parser.add_argument(
        "--trial",
        action="store_true",
        help="Write artifacts to data/trial/ instead of the real tree."
        )

    # 3. Parse arguments
    args = parser.parse_args()
    # Convert string args to Enum objects:  "BOOK_3" -> Book.BOOK_3
    target_book_enums = [getattr(Book, b) for b in args.books]

    # 4. Resolve dirs: Trial vs. Real run (helper)
    logs_dir, flow_dirs = resolve_run_dirs(args.trial)

    # 5. Start run (get run_id, logs dir)
    run_id, _ = start_run(args.trial, logs_dir)

    # 6. run question pipeline
    result = run_question_pipeline(
        run_id=run_id,
        target_books=target_book_enums,
        target_chapters=args.chapters,
        tasks_to_run=args.tasks,
        chapter_limit=args.limit,
        batch_size=args.batch_size,
        **flow_dirs
    )

    # 7. return exit code by status

    return EXIT_CODE_BY_STATUS[result.status]


if __name__ == '__main__':
    run_cli(main)
