"""
Project: SVE (ref implementation: Harry Potter Trivia)
Generation pass (Prefect flow): question generation from certified chapters.
===================================================================================

The first step of the question pipeline. This module orchestrates the flow of generating
trivia questions using Google's Gemini models (Pro & Flash). It handles API interactions,
token accounting, data lineage tracking via manifests, and per-call failure accounting.

KEY COMPONENTS:
    - Model-per-Task routing: each question type sets its own model in pipeline_config
      (GENERATION_STRATEGY), e.g. a larger model for EX/MCQ and a lighter one for FR.
      Currently all types use the same model.
    - Prefect orchestration (Retries, Logging, Artifacts)
    - Lineage tracking: Generates Manifests (intent), Prefect logs (progress),
      and Receipts (results).
    - Flexible Execution Modes: Supports *Standard* (Full), *Pilot* (Partial),
      *Demo (1-Chapter)*, and *Thematic* (cross-book) runs via CLI arguments
      and in notebook.
    - Extensible architecture: Designed for horizontal scaling;
      configuration-driven strategy allows for easy adaptation to parallel model
      execution (swimlanes to run multiple models at once, Pro / Flash) in
      future iterations.
    - Scalable cost model: Designed for the Free Tier with built-in "throttles"
      (rate limiting, batching) that can be instantly lifted via config for
      high-throughput Pay-As-You-Go execution.

PIPELINE ARCHITECTURE:
    1. **Initialization:** Setup Run IDs, Logging, preflight (certified corpus check,
    ADR-P2-026), and API connections. Saves the 'Manifest'.
    2. **Strategy (Batch) Loop:** Iterates through defined strategies (EX, MCQ, FR).
    3. **Chapter (Call) Loop:** Batches chapters, prepares prompts, and calls the API.
       - Includes 'circuit breaker' logic (stops after 5 consecutive failures).
       - Includes rate limiting logic (for Google Free-Tier utilization).
    4. **Response output ETL & Validation:** parses JSON responses, validates safety,
       calculates granular token costs, and appends to JSONL.
    5. **Reporting:** Generates a Markdown Dashboard Artifact and a final JSON Receipt.

USAGE:
    **Terminal (CLI):**
    # 1. Standard Full Run: over all chapters of Books 3, 4, 7
    $ python -m scripts.pipelines.generate_questions.generate_questions --books BOOK_3 BOOK_4 BOOK_7
    # 2. Partial pilot: e.g.  Book 4, MCQ questions only, first 5 chapters
    $ python -m scripts.pipelines.generate_questions.generate_questions --books BOOK_4 --tasks MCQ_Generation --limit 5
    # 3. Canary (targeted) run: Book 3, only chapters 15, 16
    $ python -m scripts.pipelines.generate_questions.generate_questions --books BOOK_3 --chapters 15 16
    # 4. Demo: Book 3, chapter 1, Factual Recall questions (FR)
    $ python -m scripts.pipelines.generate_questions.generate_questions --books BOOK_3 --tasks FR_Generation --limit 1
    # 5. Thematic run: using "Theme" dir / excerpt "{theme_prefix}_{descriptive_text}_{number}.txt"
    #    with batch size being the excerpts to be used within the same API call
    #    NOTE: Book.THEME_DOBBY will need to defined in Book Enum
    #          currently refused by preflight (no certified theme record yet; see ADR-P2-026)
    $ python -m scripts.pipelines.generate_questions.generate_questions --books THEME_DOBBY --batch-size 10
    # 6. Trial run: any of the above, writing to the disposable tree
    $ python -m scripts.pipelines.generate_questions.generate_questions --books BOOK_3 --tasks FR_Generation --limit 1 --trial
        **--trial:** redirects every artifact — questions, manifest, calls log,
        receipt, Prefect log file — to `data/trial/`, leaving the real run history
        untouched. Inputs (prompts, source files) are unaffected. The run_id is
        prefixed `test` rather than `run`, so a trial artifact is identifiable even
        if it lands in the wrong directory.

    **Python (Notebook/Script):** the caller starts the run, then passes its id to the flow
    >>> from scripts.pipelines.generate_questions.generate_questions import (
    ...    generation_pass, start_run, LOGS_DIR)
    >>> from core.constants import Book
    >>> run_id, _ = start_run(is_trial=False, logs_dir=nb_cfg.LOGS_DIR)
    >>> # 1. Standard Full Run
    >>> generation_pass(run_id=run_id, target_books=[Book.BOOK_3, Book.BOOK_4, Book.BOOK_7])
    >>> # 2. Partial Pilot
    >>> generation_pass(run_id=run_id, target_books=[Book.BOOK_4], tasks_to_run=['MCQ_Generation'], chapter_limit=5)
    >>> # 3. Canary Run (troubleshooting)
    >>> generation_pass(run_id=run_id, target_books=[Book.BOOK_3], target_chapters=[15, 16])
    >>> # 4. Demo Run
    >>> generation_pass(run_id=run_id, target_books=[Book.BOOK_3],chapter_limit=1)
    >>> # 5. Thematic Run
    >>> generation_pass(run_id=run_id, target_books=[Book.THEME_DOBBY], batch_size=10)
    >>> # 6. Trial Run (no --trial flag in Python; pass the directories)
    >>> import notebook_support.notebook_config as nb_cfg
    >>> run_id, _ = start_run(is_trial=True, logs_dir=nb_cfg.TRIAL_LOGS_DIR)
    >>> generation_pass(run_id=run_id,
    ...                 target_books=[Book.BOOK_3],
    ...                 chapter_limit=1,
    ...                 runs_dir=nb_cfg.TRIAL_RUNS_DIR,
    ...                 output_dir=nb_cfg.TRIAL_GENERATED_QUESTIONS_DIR,
    ...                 manifests_dir=nb_cfg.TRIAL_MANIFESTS_DIR)

FAILURE HANDLING:

Three levels, from "stop everything" to "keep going and record it":

    1. **Setup failures raise** and stop the pass before any generation call (no tokens
       spent): no strategy matched the filter, no chapter matched the filter, preflight
       refused the corpus, API key missing, prompt template empty or missing a
       placeholder, template token count failed. Logged by the crash handler.
    2. **Call-level failures** (no records came back): transport (after retries),
       no_candidates (blocked or empty), unparseable (invalid JSON or wrong shape),
       empty_result. Each writes one quarantine entry, one call entry and one log line,
       then the loop moves to the next call.
    3. **Record-level failures** (records came back, some failed a record check):
       truncated_quote (see SOURCE QUOTES), oversized_quote, and dto_construction.
       Each rejected record is quarantined; the call still succeeds and its valid
       records are written. A rejection rate at or above REJECTION_RATE_THRESHOLD
       logs a warning.

    Circuit breaker: MAX_FAILURES consecutive failed calls (level 2, or a call where
    every record was rejected) stop the current strategy; other strategies still run.
    The stop is recorded in the receipt's strategy_stops, with the chapters never attempted,
    and the pass status becomes PARTIAL.
    Accounting: per call, generated = written + rejected is checked; the receipt's saved
    totals are cross-checked against the flow's runtime totals at closeout.

SOURCE QUOTES: GETTING DIALOGUE THROUGH JSON:

Why: source_quote is copied from the chapter, and dialogue carries straight double
quotes. Inside a JSON string, a straight " ends the string. In the first book run
(Book 3) this made 2 of 33 generation calls unparseable; with a response schema it
cut quotes short instead, with no error. Evidence and trial results:
docs/run_reviews/2026-12-11_book3.md.

Layers, in the order a response meets them:
    1. Valid prompt examples (scripts/dev/check_prompt_examples.py): models copy
       their examples; invalid ones taught invalid JSON.
    2. Curly quotes in the prompt copy (curl_double_quotes, in prepare_prompt): the
       model reads “ ” instead of ", so copied dialogue has nothing that ends a
       JSON string. The corpus on disk is unchanged.
    3. Response schema (json_response_schema, sent by make_api_call): field names
       and required fields. It keeps the output valid JSON but can't tell a quote
       mark meant as text from the end of the string, which is why layers 2 and 6 exist.
    4. Parsing (extract_json_from_response): a direct parse, then a rescue of the
       outermost [...] (JSON wrapped in markdown or stray text). Anything still
       invalid, or not a list of objects, is quarantined as response_unparseable
       (call level).
    5. Straight quotes restored (straighten_record_quotes, right after the parse):
       stored records match the corpus. Layers 2 and 5 are a pair; a round-trip
       test keeps them in step.
    6. Truncation guard (quote_looks_truncated, per record): if the model still
       writes a straight ", the schema ends the quote there, just after a comma or
       colon. Quarantined as truncated_quote (record level).
    7. DraftQuestion: required fields and types; failures quarantined as
       dto_construction.

Layers 1–2 make failures rarer; layers 4, 6 and 7 make sure any that still happen
are counted in the receipt, never stored silently.

-----------------------------------------------------------------------------------
BEST PRACTICES & CONSTRAINTS:

1.  **Limited Runs (Surgical Testing):**
    When using `--limit` or `--chapters` to target specific content, it is strongly
    recommended to run **ONE BOOK AT A TIME**.
    * *Risky:* `--books BOOK_3 BOOK_4 --limit 1` (Ambiguous result order).
    * *Safe:* Run the command twice, once for each book.

2.  **Thematic / Cross-Source Generation:**
    To generate questions that require connecting dots across multiple books (e.g.,
    "Dobby's Arc"), do not try to cherry-pick chapters via CLI arguments.
    * **Methodology:** Create a "Thematic Book" folder (e.g., `data/06_books/theme_dobby/`)
        containing text files with standardized naming
        "{theme_prefix}_{descriptive_text}_{number}.txt" of the relevant excerpts.
    * **Context Window:** To allow the model to synthesize information across these excerpts,
        they must be sent in a **single API call**.
    * **Execution:** Run with a `--batch-size` equal to the number of files
        (e.g., `--batch-size 10`) so they are all loaded into one prompt context.
------------------------------------------------------------------------------------
Author: Reema Sipra
Date: November 2025 (updated Nov 2026)

Attribution:
    This pipeline architecture and strategy (key components listed such as model-per-task,
    flexible execution modes) were designed by the author.
    The core generation logic was refactored from the author's original
    `run_experiments_v2.py` script. Implementation of the Prefect orchestration
    layer (Tasks, Flows, Artifacts) and specific logging patterns were developed
    with collaborative assistance from LLM tools (Gemini 3 Pro). The AI acted as a pair
    programmer for code refinement, troubleshooting complex logic, and iterative
    design of MLOps best practices.
-----------------------------------------------------------------------------------
"""
## SETUP
import os
import sys
from datetime import datetime, timezone
import time
import argparse
import logging
from pathlib import Path
from typing import List, Optional, Dict, Any, Tuple, NoReturn
import json
import random
import re
import uuid
from collections import Counter
from collections.abc import Sequence, Callable
from dataclasses import dataclass

from dotenv import load_dotenv
from google import genai
from google.genai import types
from prefect import flow, task, get_run_logger #pipeline orchestrator
from prefect.artifacts import create_markdown_artifact
from prefect.cache_policies import NO_CACHE
from rich.console import Console
from rich.markdown import Markdown
from pydantic import BaseModel, ValidationError

# IMPORT PROJECT CONFIGURATION
# Using the "Src Layout" (pip install -e .)
from core.constants import Book, QuestionSource, QuestionType
from core.models import CorpusId, DraftQuestion, Sha256Hex
from core.telemetry import FailureMode, GenerationCallEntry, QuarantineEntry, StrategyStop, PassStatus
from scripts.pipelines.generate_questions.prompts.pipeline_config import (GENERATION_STRATEGY,
                                                                          GEN_STRATEGY_VERSION,
                                                                          REJECTION_RATE_THRESHOLD,
                                                                          MAX_FAILURES, DEFAULT_BATCH_SIZE,
                                                                          MAX_SOURCE_QUOTE_CHARS)
from scripts.corpus.preflight import run_preflight
import notebook_support.notebook_config as nb_cfg

## CONSTANTS

# Main Paths
PROMPTS_DIR = nb_cfg.PROMPTS_DIR
OUTPUT_DIR = nb_cfg.GENERATED_OUTPUT_DIR     # final pass's questions: finished, waiting for review
CHECKPOINTS_DIR = nb_cfg.GENERATED_CHECKPOINTS_DIR  # earlier passes' questions: never moved
CONFIG_PATH = nb_cfg.PROJECT_ROOT / 'config.env'

# Reporting Paths (centralized)
PIPELINE_LOGS_ROOT = nb_cfg.PIPELINE_LOGS_ROOT  # parent dir
MANIFESTS_DIR = nb_cfg.MANIFESTS_DIR            # run manifests (run plans before execution)
RUNS_DIR = nb_cfg.RUNS_DIR                      # run receipts + call logs (after execution)
LOGS_DIR = nb_cfg.LOGS_DIR                      # Prefect file-handler output

# ARTIFACT NAMING
# standardized unique identifier for this question_generation script with version
PIPELINE_ID = "pipe_q_gen_v00"

# Standard suffixes for run artifacts (see build_run_artifact_path)
MANIFEST = "manifest.json"
CALLS    = "calls.jsonl"
RECEIPT  = "receipt.json"
QUARANTINE = "quarantine.jsonl"
QUESTIONS = "questions.jsonl"

LLM_PASS_GEN = 'generation'

# standardized llm pass payload shape
@dataclass(frozen=True)
class PassResult:
    """
    What a pass hands back to its caller: its outcome and the questions for the next
    step. In-memory only (never written); the full accounting is in the receipt.
    """
    llm_pass: str
    status: PassStatus
    # Sequence (read-only) of DraftQuestion, LexDraftQuestion, or BronzeStandard
    questions: Sequence[DraftQuestion]
    receipt_path: Path  # Path to the receipt file (json) for this pass

# Override http request options (prevent rpd saturation)
# SDK 500 retry policy: same as SDK default but with 30s budget instead of 600s
# See the make_api_call docstring for why.
SDK_RETRY = types.HttpRetryOptions(
    attempts=5,
    initial_delay=1.0,          # seconds
    max_delay=10.0,             # seconds
    exp_base=1.3,
    http_status_codes=[503],
)
HTTP_OPTIONS = types.HttpOptions(
    timeout=60_000,             # milliseconds (60s) —> note: retry delays above are in seconds
    retry_options=SDK_RETRY,
)

# GENERATION_STRATEGY: Predefined models for each question type (model-per-type based
# on experimentation) imported from src/ds_utils/ds_constants

class RunIDFilter(logging.Filter):
    """Injects a default run_id on any log record missing one, so the
    file formatter's %(run_id)s never KeyErrors on Prefect's own logs."""
    def __init__(self, run_id: str):
        super().__init__()
        self.run_id = run_id
    def filter(self, record):
        if not hasattr(record, "run_id"):
            record.run_id = self.run_id
        return True

## TASKS AND HELPERS

def short_uuid(n=8) -> str:
    """
    Generates a concise, random alphanumeric identifier based on UUID4.
    This is used to create readable unique IDs for pipeline runs, batches, and calls
    where a full 32-character UUID would be too verbose for filenames or logs.

    Args:
        n (int, optional): The length of the identifier to generate. Defaults to 8.

    Returns:
        str: A random hexadecimal string of length `n` (e.g., "a1b2c3d4").
    """
    return uuid.uuid4().hex[:n]

def build_run_artifact_path(directory: Path, run_id: str, llm_pass: str, kind: str) -> Path:
    """
    Build the standard path for a run artifact: `{run_id}_{llm_pass}_{kind}`.

    Every artifact a pass produces starts with the same stem, so one run's
    manifest, calls log, receipt and checkpoints sort together, and all passes
    of a run are found by globbing the run_id. Both pipelines call this, so the
    convention cannot drift between them.

    Callers pass their own `llm_pass` — shared helpers must never hardcode one,
    or a pass will write over another's artifacts

    Args:
        directory: where it lives — RUNS_DIR, MANIFESTS_DIR, OUTPUT_DIR.
        run_id: shared by every artifact of one end-to-end run.
        llm_pass: "generation", "lex_enrichment", "semantic_enrichment".
        kind: the suffix — a constant (MANIFEST, CALLS, RECEIPT, QUARANTINE,
            QUESTIONS)
    """
    return directory / f"{run_id}_{llm_pass}_{kind}"

def append_jsonl(entry: dict | BaseModel, file_path: Path) -> None:
    """
    Append one record dict to a jsonl file, creating it if absent.

    Used for artifacts that accumulate during a run (call entries, quarantine)
    so that a run interrupted partway still leaves what it produced
    on disk.

    Accepts a model or a plain dict. Dumping here rather than at the call site
    keeps the serialisation options in one place, so they cannot drift between
    callers

    For DTO batches written whole, see `write_jsonl_checkpoint`.
    """
    if isinstance(entry, BaseModel):
        # mode="json" so enums serialise to their value (so "QuestionType.FR"
        # is written as "FR".
        # All fields are written, including optional ones set to None, so a missing
        # key means the entry's shape lacks that field.
        entry = entry.model_dump(mode="json")
    with open(file_path, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")

# helper to create quarantine entry for a failed record for logging
def build_quarantine_entry(run_id: str,
                           question_type: QuestionType,
                           call_id: str,
                           llm_pass: str,
                           error: Exception | str,
                           failure_mode: FailureMode,
                           raw_record: str|dict|None = None,
                           finish_reason: str|None = None,
                           record_ids: list[str]|None = None,
                           ) -> QuarantineEntry:
    """
    Build quarantine entry: failure context with evidence for troubleshooting

    The raw response is stored in full (max_output_tokens already caps its size). Until
    Dec 2026 long responses kept only their first and last 1,000 characters, which could
    drop the part a parse error pointed at (run review 2026-12-11, finding 3).
    raw_record_truncated is None when there is no response, False otherwise.
    """

    return QuarantineEntry(
        run_id = run_id,
        question_type = question_type,
        call_id = call_id,
        llm_pass =  llm_pass,
        error = str(error),
        failure_mode= failure_mode,
        raw_record = raw_record,
        finish_reason= finish_reason,
        record_ids= record_ids,
        raw_record_truncated = None if raw_record is None else False,
    )

@task # filter for flexibility in case not planning to run all question types in GENERATION_TYPE (default is all)
def filter_strategy(strategy: List[Dict], tasks_to_run: Optional[List[str]] = None) -> List[Dict]:
    """
    Selects specific generation tasks to run.
    If tasks_to_run is None or empty, returns the full strategy (Default).
    """
    logger = get_run_logger()

    # Default: run everything
    if not tasks_to_run:
        logger.info("🌍 No filter applied. Running FULL strategy.")
        return strategy

    # filter: select specific tasks
    active_strategy = [config for config in strategy if config['task_name'] in tasks_to_run]

    # Validation: Warn if nothing matched (e.g. typo)
    if not active_strategy:
        logger.warning("⚠️ Filter '%s' matched 0 tasks! Check your spelling.",tasks_to_run)
        return []

    logger.info("Strategy filtered to %s tasks: %s", len(active_strategy),tasks_to_run)
    return active_strategy


def configure_file_logging(run_id: str, logs_dir: Path) -> Path:
    """
    Attach a file handler to the process-wide `prefect` logger, so every log line
    in this process (all flows and tasks, plus Prefect's own) is also written to
    disk, in addition to the Prefect UI / database. The file survives local
    database clears and can be grepped.

    Call once per run, by the caller that starts the run (never inside a flow):
    the handler is process-wide, so attaching it again would write every line twice.

    Args:
        run_id: Identifier of the run; names the log file and is stamped on any
            log record that doesn't already carry one.
        logs_dir: Folder the log file is written to (the real or trial logs folder).

    Returns:
        Path of the log file, `{logs_dir}/{run_id}.log`.
    """
    # Path setup: (run-scoped) the handler attaches to the process-wide
    # prefect logger, so one file captures every pass in this process
    # log filename
    log_file = logs_dir / f"{run_id}.log"

    # Hook into the existing 'prefect' logger
    # Note: This ensures we capture both our logs AND Prefect's system logs
    logger = logging.getLogger("prefect")

    # Create the File Handler (The Writer)
    fh = logging.FileHandler(log_file)
    fh.setLevel(logging.INFO)

    # Create formatter: Define Format (Time | Level | Message)
    formatter = logging.Formatter(
        '%(asctime)s | TRACE:%(run_id)s | %(levelname)s | %(message)s'
    )
    fh.setFormatter(formatter)

    # Filter guarantees run_id exists on every record
    fh.addFilter(RunIDFilter(run_id))

    # Add handler to logger (to send a copy to this local file handler as well)
    logger.addHandler(fh)

    return log_file


## RUN-LEVEL HELPERS

# Exit codes: one definition for every CLI. run_cli and each main() use the
# constants; EXIT_CODES_HELP is the --help version. Keep the two in step.
EXIT_SUCCESS = 0
EXIT_CRASH = 1
EXIT_PARTIAL = 3
EXIT_FAILED = 4
EXIT_INTERRUPTED = 130

EXIT_CODE_BY_STATUS = {
    PassStatus.SUCCESS: EXIT_SUCCESS,
    PassStatus.PARTIAL: EXIT_PARTIAL,
    PassStatus.FAILED: EXIT_FAILED,
}

EXIT_CODES_HELP = """\
Exit codes:
  0    SUCCESS  every pass did what it planned; safe to continue automatically
  1    crash    an unexpected exception (see the traceback in the log)
  2    usage    bad command-line arguments (argparse)
  3    PARTIAL  questions produced, but a pass fell short; a person decides next
  4    FAILED   the run completed, but produced nothing to validate
  130  stopped  interrupted with Ctrl+C
"""

def resolve_run_dirs(is_trial: bool) -> tuple[Path, dict[str, Path]]:
    """
    Pick the run's output folders (real or trial) and make sure they exist.

    This is the single place where folders are checked before a CLI run.
    Code downstream (the flows, save_run_completion, the writers) trusts
    these folders and does not check them again.

    - Trial: folders live under data/trial/ and are created if missing.
      The trial tree is meant to be deleted wholesale, so absence is normal.
    - Real: folders must already exist. A missing one means a wrong path or
      config, so it fails fast instead of writing to a new, wrong folder.

    Args:
        is_trial: True for the disposable trial tree, False for the real tree.

    Returns:
        (logs_dir, flows_dirs):
        - logs_dir: folder for the run's log file. Passed to start_run.
        - flow_dirs: {"runs_dir", "checkpoints_dir", "output_dir", "manifests_dir"}.
          Keys match the flows' parameter names, so it can be passed as **flow_dirs.

    Raises:
        FileNotFoundError: a real folder is missing (names the folder).

    Guarantees:
        All five folders exist on return.
    """
    if is_trial:
        logs_dir = nb_cfg.TRIAL_LOGS_DIR
        runs_dir = nb_cfg.TRIAL_RUNS_DIR
        checkpoints_dir = nb_cfg.TRIAL_GENERATED_CHECKPOINTS_DIR
        output_dir = nb_cfg.TRIAL_GENERATED_OUTPUT_DIR
        manifests_dir = nb_cfg.TRIAL_MANIFESTS_DIR

    else:
        logs_dir = LOGS_DIR
        runs_dir = RUNS_DIR
        checkpoints_dir = CHECKPOINTS_DIR
        output_dir = OUTPUT_DIR
        manifests_dir = MANIFESTS_DIR

    flow_dirs = {"runs_dir": runs_dir,
                 "checkpoints_dir": checkpoints_dir,
                 "output_dir": output_dir,
                 "manifests_dir": manifests_dir}

    # trust boundary check for pipeline: ensure the directories exist (trial dirs are
    # created if missing)
    all_dirs = [logs_dir, *flow_dirs.values()]
    for d in all_dirs:
        if is_trial:
            d.mkdir(parents=True, exist_ok=True)  # Ensure trial dirs exist
        elif not d.is_dir(): # if real run, raise error if any dir is missing
            raise FileNotFoundError(f"Run folder missing: {d}")

    return logs_dir, flow_dirs


def add_generation_args(parser: argparse.ArgumentParser) -> None:
    """
    Add the generation arguments shared by every CLI that runs generation.

    Used by the generation pass and the pipeline orchestrator so both accept
    the same options with the same choices and help text. Defined once here
    so the two CLIs cannot drift apart.

    Adds: --books (required), --chapters, --tasks, --limit, --batch-size.

    Not included: --trial and any module-specific options. Each main() adds
    those itself, along with its own description and epilog.

    Args:
        parser: the caller's parser; arguments are added to it in place.
    """
    # 1. Add the '--tasks' argument
    # For selective GENERATION_STRATEGY runs instead of full execution
    parser.add_argument(
        "--tasks",
        nargs="+", # Accepts 1 or more values
        choices=[c["task_name"] for c in GENERATION_STRATEGY],
        metavar="TASK",
        help=f"One or more of: {', '.join(c['task_name'] for c in GENERATION_STRATEGY)}. Default is ALL.",
        default=None
    )
    # 2. limit number of chapters (e.g 1 for demo mode)
    parser.add_argument("--limit", type=int, help="Limit number of chapters (for testing).")

    # 3. select a specific book(s) to use
    parser.add_argument(
        "--books",
        nargs="+",
        choices=["BOOK_3", "BOOK_4", "BOOK_7"], # Constrain inputs
        metavar="BOOK",
        required=True,
        help="Required. One or more of: BOOK_3, BOOK_4, BOOK_7."
    )

    # 4. Select specific chapters
    parser.add_argument(
        "--chapters",
        nargs="+",
        type=int,
        metavar="N",
        help="Specific chapter numbers to run (e.g. 1 5 10). Default are all chapters in book.",
        default=None
    )
    # 5. Number of chapters to batch together in a single API call.
    #    Default 1: each chapter gets its own quota by structure (ADR-P2-028).
    parser.add_argument(
        "--batch-size",
        type=int,
        default=DEFAULT_BATCH_SIZE,
        metavar="BATCH_SIZE",
        help="Chapters per API call. Default: 1, so each chapter gets its own 4-6 questions per type. "
             "Above 1, a call's questions are shared across its chapters.",
    )


def run_cli(main_fn: Callable[[], int]) -> NoReturn:
    """
    Run a CLI main function and end the process with the right exit code.

    The outermost layer of every CLI entry point: however main_fn ends,
    it becomes an exit code the shell or CI can act on.

    | How main_fn ends        | Exit code                | Logged as                  |
    |-------------------------|--------------------------|----------------------------|
    | returns normally        | main_fn's return value   | (main_fn logs its own run) |
    | Ctrl+C                  | 130                      | warning, one line          |
    | any other exception     | 1                        | error, with full traceback |
    | argparse --help / error | 0 / 2                    | (argparse prints it)       |

    SystemExit (argparse --help and usage errors) is not caught: it passes
    through with argparse's own code.

    Crashes before start_run go to the console only; there is no run
    (no run_id, no log file) to record them in.

    Args:
        main_fn: takes no arguments and returns an exit code.

    Usage:
        if __name__ == "__main__":
            run_cli(main)
    """

    try:
        exit_code = main_fn()

    except KeyboardInterrupt:
        # This catches Ctrl+C
        # TODO Consider: can call a cleanup function e.g., save_partial_results()
        logger = logging.getLogger("prefect")
        logger.warning("⏹️ Run interrupted (Ctrl+C): output may be incomplete.")
        sys.exit(EXIT_INTERRUPTED) # Standard exit code for Script Terminated by Ctrl-C

    except Exception:  # pylint: disable=broad-exception-caught
        # This catches crashes
        logger = logging.getLogger("prefect")
        logger.exception("💥 Run crashed")
        sys.exit(EXIT_CRASH)

    sys.exit(exit_code)


def start_run(is_trial: bool, logs_dir: Path) -> tuple[str, Path]:
    """
    Start a run: mint its run id, attach file logging, and announce both.

    Run-level setup, done once by whoever starts the run (a module's `__main__`,
    later the orchestrator), never inside a flow: every pass of the run shares
    the run id, and the file handler is process-wide, so it catches the log
    lines of every flow that runs after it.

    Args:
        is_trial: True for a trial run; the run id gets a 'test' prefix instead
            of 'run', so a trial artifact is recognisable even if it lands in
            the wrong folder.
        logs_dir: Folder for the run's log file (the real or trial logs folder).

    Returns:
        The run id (e.g. 'run20261207_1a2b3c4d') and the path of its log file.
    """
    run_id = f"{'test' if is_trial else 'run'}{datetime.now().strftime('%Y%m%d')}_{short_uuid()}"
    # attaches the file handler first to the logger, so all subsequent log messages go
    # to the file (and the console)
    log_path = configure_file_logging(run_id, logs_dir)
    # the process-wide logger
    logger = logging.getLogger("prefect")
    logger.info("Starting run %s; UI Logs mirroring to: %s", run_id, log_path)

    return run_id, log_path

## Tasks and helpers for gen flow

@task  #configure the API
def configure_api(config_path: Path) -> genai.Client:
    """
    Load the Gemini API key and create a configured client.

    Reads GEMINI_API_KEY from `config_path` (.env) or, if the file is missing,
    from system environment variables (local and cloud/CI). The client carries
    the connection settings for every call made through it: the key and
    HTTP_OPTIONS (per-request timeout + 503 retry policy). Request-level settings
    that shape the output (model, temperature, response format) belong in each
    call's GenerateContentConfig, not here.

    Args:
        config_path: path to the .env file holding GEMINI_API_KEY.

    Returns:
        genai.Client: configured client; pass it to make_api_call /
        measure_template_tokens.

    Raises:
        ValueError: GEMINI_API_KEY not found in the file or the environment.
    """

    # 1. Safety check: confirm file exists
    if not config_path.exists():
        get_run_logger().warning("Config file not found at: %s", config_path)
        get_run_logger().warning("Attempting to use system environment variables...")

    # 2. load config
    load_dotenv(dotenv_path=config_path)

    # 3. verify the key (this works for both local and cloud/CI dep) > config injected directly here
    api_key = os.environ.get('GEMINI_API_KEY')
    if not api_key:
        raise ValueError("Error: GEMINI_API_KEY not found in the config file.")

    # 4: create gemini client instance: configure api and http request options
    # HTTP_OPTIONS carries timeout + 503 retry policy
    client = genai.Client(api_key=api_key, http_options=HTTP_OPTIONS)
    return client

# select different dirs for book vs. thematic runs
def determine_target_folder(target_books: List[Book]) -> Path:
    """
    Selects the correct data subdirectory based on the target type.
    Logic:
        - If ANY requested target contains "THEME" in its name,
          we assume a Thematic Run and switch to the themes folder.
        - Otherwise, defaults to the standard books folder.
    Args:
        target_books (List[Book]): A list of Book Enum members defining which
                      books to process (e.g., [Book.BOOK_3, Book.BOOK_4]).
    """
    # Check if any enum member is a Theme (e.g. Book.THEME_DOBBY)
    is_thematic = any("THEME" in b.name for b in target_books)

    if is_thematic:
        return nb_cfg.THEMES_DIR
    return nb_cfg.BOOK_TEXT

@task # get list of Paths for all the chapters for selected books ready for formatting the prompt template per run
def get_chapters(target_books: list[Book],
                 target_book_folder: Path,
                 chapter_filter: Optional[List[int]] = None,
                 chapter_limit: Optional[int] = None) -> List[Path]:
    """
    Scans, filters, and limits chapter files.

    **Processing Logic & Precedence:**
    1. **Scan:** Find files matching the Target Books.
    2. **Filter first:** Keep only specific chapter numbers (if `chapter_filter` is set).
    3. **Sort second:** Order alphanumerically.
    4. **Limit last:** Slice the top N files (if `limit` is set)
    *Example:* Requesting chapters `[15, 16, 17]` with `limit=1` returns only `[15]`.
    This is useful for isolating and re-running specific chapters that failed
    without processing the whole book again."

    **Critical Assumption (File Naming Contract):**
    This task assumes all files in `target_book_folder` follow a strict naming
    convention generated by the `extract_hp_corpus' script.
    - Format: `"{book.value}chapter_{NN}.txt"` (chapter number zero-padded to 2 digits)"`
    - Example: `prisoner_of_azkaban_chapter_01.txt`

    The logic relies on `split('_')[-1]` to extract the chapter number for filtering/sorting.
    Files violating this format will be skipped or cause sorting errors.

    Args:
        target_books (List[Book]): A list of Book Enum members defining which
                                   books to process (e.g., [Book.BOOK_3, Book.BOOK_4]).
        target_book_folder (Path): Folder holding the source files (from determine_target_folder).
        chapter_filter (List[int], optional): Allows for optional filtering of content by
                                  chapter number (e.g. [1, 5]).
        chapter_limit: Maximum number of chapters to return.

    Returns:
        List[Path]: A list of pathlib.Path objects for every matching text file,
                    sorted alphanumerically to ensure deterministic processing order.
    """
    books_dir = target_book_folder
    # convert Enums to a tuple of strings for startswith()
    prefixes = tuple(book.value for book in target_books)

    # find all the chapter files by book name (prefix in the filename)
    relevant_file_paths = [p for p in books_dir.iterdir() if p.name.startswith(prefixes)]
    selected_chapter_paths = relevant_file_paths  # default to all if no filter applied

    # filter by chapter only when requested
    if chapter_filter:
        # initialize filtered list
        filtered_files = []
        for p in relevant_file_paths:
            try:
                # standardized chapter names, e.g. "prisoner_of_azkaban_chapter_12.txt"
                num = int(p.stem.split("_")[-1])
                if num in chapter_filter:
                    filtered_files.append(p)
            except ValueError: # if a single file fails
                get_run_logger().warning(
                    "⚠️ Skipping file with non-standard name (can't parse chapter number): %s", p.name)
                continue
        if not filtered_files:  # no chapter matched the filter: stop rather than run on nothing
            raise ValueError(
                f"No chapters matched the filter {chapter_filter} in {target_books}. "
                f"Check chapter numbers and naming convention.")
        selected_chapter_paths = filtered_files

    # 3. Sort
    sorted_files = sorted(selected_chapter_paths)

    # 4. Apply  chapter limit
    if chapter_limit:
        sorted_files = sorted_files[:chapter_limit]

    return sorted_files

# flag if run is 'full_book' (i.e. all + full chapter runs)
def get_run_scope(chapter_limit: Optional[int], chapter_filter: Optional[List[int]]) -> str:
    """
    Determines if this is a 'full_book' run or a 'partial_pilot' based on constraints.
    Logic:
        - If ANY limit or filter is applied -> "partial_pilot"
        - If NO constraints are applied -> "full_book"
    """
    if chapter_limit is not None or chapter_filter is not None:
        return "partial_pilot"
    return "full_book"

@task
def save_run_manifest(run_id: str, pipeline_id: str, active_strategy: list,
                      llm_pass: str, target_books: List[Book], chapters: list,
                      run_timestamp: str, run_scope: str,
                      manifests_dir: Path, corpus_id: str,
                      chapter_sha256: dict[str, str]) -> None:
    """
    Saves the execution plan (*recipe*) before execution starts. This is to help distinguish
    between attempted runs (e.g aborted, crashed) vs. successful runs (with full reporting,
    artifacts)

    Not written for a malformed invocation: a run with no strategy to execute
    fails before this point, since there is no plan to record.

    Full run-level traceability / reproducibility:
        - run_manifest *here* (what was planned, written before execution)
        - questions jsonl (the DTOs produced, one record per line)
        - calls jsonl (one accounting line per API call)
        - run_receipt (summary of one LLM pass: settings, totals,
            status)

    Args:
        run_id: The unique UUID for this pipeline execution.
        pipeline_id: The versioned identifier for this script logic (e.g., 'pipe_q_gen_v0').
        active_strategy: The list of active (filtered if applicable) generation configs
        (models, prompts) to be executed.
        target_books: The specific list of Book enums targeted in this run.
        chapters: The specific list of chapters file paths selected for this run.
        corpus_id: certified corpus the run's chapters were verified against (from preflight).
        chapter_sha256: chapter file name -> certified sha256, as verified by preflight.
    """
    # Edit question_type dict to json compatible formats
    formatted_strategy = []
    for config in active_strategy:
        clean = config.copy()
        if isinstance(clean.get('prompt_file'), Path):
            clean['prompt_file'] = clean['prompt_file'].name  # drop folder name
        # The schema is a class (not JSON-serialisable): record its name instead,
        # so the manifest shows whether the run sent a response schema
        schema = clean.pop('json_response_schema', None)
        # e.g. "list[GenStdResponse]"
        clean["json_response_schema"] = repr(schema) if schema is not None else None
        formatted_strategy.append(clean)

    manifest = {
        "identifiers": {"run_id": run_id, "pipeline_id": pipeline_id},
        "run_timestamp": run_timestamp,
        "scope": {
            "type": run_scope,
            "target_books": [b.name for b in target_books],
            "corpus_id": corpus_id,
            "total_chapters": len(chapters),
            "chapter_files": [p.name for p in chapters],
            "chapter_sha256": chapter_sha256,
            # transformations applied to source text before adding to prompt
            # (see SOURCE_TEXT_TRANSFORMS)
            "source_text_transforms": [t.__name__ for t in SOURCE_TEXT_TRANSFORMS],
        },
        "strategy": formatted_strategy
    }
    # Save manifest with standardized name
    filename = build_run_artifact_path(manifests_dir, run_id, llm_pass, MANIFEST)
    with open(filename, 'w', encoding='utf-8') as f:
        json.dump(manifest, f, indent=2)

    get_run_logger().info("Manifest saved: %s", filename)

# Measure the prompt template's token count once per strategy, at the start of the run
@task(cache_policy=NO_CACHE, retries=2)
def measure_template_tokens(client: genai.Client, model_name:str, prompt_path: Path) -> int:
    """
    Count the tokens in the raw prompt template (Metric 1: 1_input_template).

    The template is the fixed part of every prompt for a strategy, so it is
    measured once per strategy and used to split each call's input tokens into
    template vs payload (chapter text). Note: templates are below Gemini's
    implicit-caching minimum, so this fixed part is not actually cached by the
    API.

    Not Prefect-cached (cache_policy=NO_CACHE): the client input can't be hashed
    into a cache key, and the count should always reflect the template file as
    it is now.

    Args:
        client: configured genai.Client (from configure_api).
        model_name: model whose tokenizer to count with.
        prompt_path: path to the prompt template file.

    Returns:
        int: template token count.

    Raises:
        ValueError: if the template file is empty (a prompt problem, raised
            before any API call).
        ValueError: if count_tokens returns no total (an unexpected API
            response).
        Neither is caught by the flows: a setup failure stops the pass before
        any generation calls are made (no tokens spent), consistent with other
        config errors.
    """
    # read the raw template (before formatting -> adding the chapter text, source_info etc)
    template_text = prompt_path.read_text(encoding="utf-8")

    # an empty template is a prompt problem: stop before any API call
    if not template_text.strip():
        raise ValueError(f"Prompt template is empty: {prompt_path.name}")

    # use API's tokenizer for count
    response = client.models.count_tokens(model=model_name,
                                          contents=template_text)
    if response.total_tokens is None:
        raise ValueError(f"count_tokens returned no total for {prompt_path.name}")

    return response.total_tokens

# flexible chunking of chapters for api calls
def chunk_list(chapter_list: list, batch_size: int):
    """
    Yields successive chunks from the list. Defines chunk sizes to allow for using
    multiple chapters to be processed together instead of just one at a time.
    Args:
        chapter_list (list): list of chapter Paths to iterate through
        batch_size (int): the number of chapters per chunk
    """
    for i in range(0, len(chapter_list), batch_size):
        yield chapter_list[i:i + batch_size]


# --- source_quote: curly quotes in transit + truncation guard ---
# Layers 2, 5 and 6 of SOURCE QUOTES in the module docstring.

# Curly quotes in transit: added to the prompt copy (curl_double_quotes) and
# removed right after the generation parse (straighten_record_quotes). The pair
# keeps straight " out of the model's JSON strings; nothing downstream sees curly quotes.
CURLY_OPEN_QUOTE = "“"
CURLY_CLOSE_QUOTE = "”"
STRAIGHT_QUOTE = '"'
# Fields the model copies from the chapter (measured on Book 3: only source_quote
# carries double quotes). Add a field here if that changes.
QUOTE_FIELDS = ("source_quote",)

# A straight double quote that opens speech: at the start of the text, or after
# whitespace / an opening bracket. Every other straight double quote closes speech.
_OPENING_DOUBLE_QUOTE = re.compile(r'(?:^|(?<=[\s(\[]))"')

# json parsing help for source quote in prompts
def curl_double_quotes(text: str) -> str:
    """
    Convert straight double quotes to curly ones in a prompt copy of source text.

    When parsing LLM responses unescaped characters can cause errors when converting
    to JSON. For example, a straight " ends a JSON string. When the model copies dialogue
    into source_quote, straight quotes break JSON mode or, with a response schema,
    silently truncate the quote. Curly quotes are ordinary characters in JSON.

    Paired with `straighten_record_quotes`, which undoes the conversion right
    after the generation parse; a round-trip test keeps the two in step.

    Rule (decided by the character before each quote):
        - at the start of the text, or after whitespace or ( or [  → “
        - anything else (after a letter, punctuation, a dash, ...)  → ”
        Looking at one character, rather than alternating open/close, keeps
        speech that runs over paragraphs (no closing mark at the paragraph end)
        from putting the rest of the chapter out of step.

    Known limitation (measured 16 Dec 2026, 96 chapters, 32,264 double quotes):
        Chapter files are one line each, and some paragraph joins have no space
        (e.g. a sentence ending in "." running straight into an opening quote).
        At those joins the rule sees no whitespace and writes a closer where an
        opener belongs: about 17% of quotes face the wrong way. Cosmetic only:
        JSON safety doesn't depend on direction, and straighten_record_quotes
        turns every curly quote back into " after parsing.
        Alternating open/close per line was measured too and was worse (a
        chapter is one line, and 40 of 96 have an odd quote count, so it goes
        out of step for the rest of the chapter).

    Scope:
        Applied to the prompt copy only. The certified corpus on disk is never
        changed, so its hashes stay valid. straighten_record_quotes turns curly
        quotes back into straight ones right after parsing, so stored records
        hold straight quotes, like the corpus.
        Apostrophes (') are left unchanged: they don't break JSON.

    Args:
        text: chapter text as read from the corpus.

    Returns:
        The same text with no straight double quotes.
    """
    # 1. First pass: replace all opening straight quotations with curly openers
    text = _OPENING_DOUBLE_QUOTE.sub(CURLY_OPEN_QUOTE, text)

    # 2. second pass: all remaining straight quotations are replaced with curly closers
    return text.replace(STRAIGHT_QUOTE, CURLY_CLOSE_QUOTE)


# To deal with parsing error (unescaped quotation marks in quotes) - we replaced them with
# curly quotes (treated as str). This introduced a minor discrepancy between the source text
# and the model prompt. For reproducibility in future, the run manifest will record these
# transformations.

# Sequence of transformations applied to each chapter's prompt copy only.
# `prepare_prompt` applies them and the run `manifest` records their names using
# this tuple.
SOURCE_TEXT_TRANSFORMS: tuple[Callable[[str], str], ...] = (curl_double_quotes,)


# helper for straighten_record_quotes
def straighten_double_quotes(text:str) -> str:
    """
    Turn curly double quotes back into straight ones.

    Reverses curl_double_quotes for a single string. Safe to apply to every curly
    quote: the corpus has none, so all of them came from the prompt-copy conversion.
    Paired with curl_double_quotes; the round-trip test keeps the two in step.
    """
    text = text.replace(CURLY_OPEN_QUOTE, STRAIGHT_QUOTE)
    text = text.replace(CURLY_CLOSE_QUOTE, STRAIGHT_QUOTE)

    return text

# straighten curly quotations in select record fields using helper
def straighten_record_quotes(record:dict[str, Any]) -> dict[str, Any]:
    """
    Undo the prompt-copy quote conversion in a parsed generation record.

    Returns a new dict; only fields in QUOTE_FIELDS that hold a str are
    straightened (Book 3: only source_quote carries quotes). Missing or
    non-str values pass through unchanged so DraftQuestion rejects them
    (dto_construction) instead of this helper crashing.
    """

    return {
        key: straighten_double_quotes(value)
        if key in QUOTE_FIELDS and isinstance(value, str) else value
        for key, value in record.items()
        }


# Schema truncation: the decoder ends source_quote at the first unescaped speech mark,
# which in prose follows a comma or colon (`," she said`, `he said, "`).
# Book 3 run (JSON mode, can't truncate): 0 of 137 quotes end in , or :.
TRUNCATION_ENDINGS = (",", ":")

def quote_looks_truncated(quote: Any) -> bool:
    """
    Return True if source_quote ends mid-clause: the schema truncation signature.

    With a response schema, a straight " the model writes inside source_quote ends
    the string there; in prose that mark follows a comma or colon. Non-str values
    return False, so DraftQuestion rejects them (dto_construction).
    Misses a truncation after . or ! (the quote is then still a whole sentence).
    See SOURCE QUOTES in the module docstring.

    Args:
        quote: the record's source_quote as parsed from the response, before any
            validation. Usually a str, but the model can omit it or send another
            type (None, a number), hence Any. Only a str is checked; anything else
            returns False so DraftQuestion rejects it (dto_construction) instead of
            this check crashing.

    Returns:
        True if the quote ends in , or : (ignoring trailing whitespace), else False.
    """
    return isinstance(quote, str) and quote.rstrip().endswith(TRUNCATION_ENDINGS)

# -- Prompt prep
@task  # prepare prompt template + text insersts (chapters for ground, chapter reference)
def prepare_prompt(chapter_path: List[Path], prompt_path:Path) -> str:
    """
    Reads a batch of chapter files and a prompt template to construct the final prompt.

    It combines the text of two chapters (batching) and dynamically generates
    the 'valid_source_list' based on the filenames provided. It can handle reading a
    single chapter as well.

    Args:
        chapter_paths (List[Path]): A list of paths to the text files (chapters) to process.
        prompt_path (Path): The path to the text file containing the prompt template.

    Returns:
        str: The fully formatted prompt string ready for the API.
    """
    # get the prompt template location for the specific experiment run and read it
    prompt_template = prompt_path.read_text(encoding="utf-8")

    # Integrity checks for the prompt template from unit testing
    #1. incase the prompt template is empty
    if not prompt_template or prompt_template.isspace():
        raise ValueError(f"Prompt template file is empty: {prompt_path.name}")
    #2. if the prompt template doesn't have a placeholder for the chapters (source text)
    if "{source_text}" not in prompt_template:
        raise ValueError("Prompt template is missing the required '{source_text}' placeholder.")
    #3. if the prompt template doesn't have a placeholder for the source info (references)
    if "{valid_source_list}" not in prompt_template:
        raise ValueError(
            f"Prompt template {prompt_path.name} is missing the required '{{valid_source_list}}' placeholder.")

    # Read and combine the two source text / chapter files
    source_texts = []
    source_info = []
    for path in chapter_path:
        # read the chapter
        text_content = path.read_text(encoding="utf-8")
        # Prevent silent failure (empty source files)
        if not text_content or text_content.isspace():
            raise ValueError(f"Source file is empty or contains only whitespace: {path}")
        # add chapter to source_text list (also apply text transformations (e.g. straight to
        # curly quotes) to avoid errors in parsing llm response into json)
        for transform in SOURCE_TEXT_TRANSFORMS:
            text_content = transform(text_content)
        source_texts.append(text_content)
        # extract the ref. from the chapter file name -> standardized as "Bookname_chapter_number"
        source_info.append(path.stem.replace("_", " ").title())

    # prepare chapters and source_info into str format
    combined_text = "\n\n--- END OF CHAPTER ---\n\n".join(source_texts)
    formatted_options_str = "\n".join(f"- \"{option}\"" for option in source_info)

    # asselmble and return the final prompt
    final_prompt = prompt_template.format(
        source_text=combined_text,
        valid_source_list=formatted_options_str
        )
    return final_prompt

# To handle the 429 error caused by time sliding window (exceeding RPM limit for free-tier)
# -> pipeline retries with larger delays.
@task(cache_policy=NO_CACHE, retries=3, retry_delay_seconds=[60, 120, 300])
def make_api_call(client: genai.Client,
                  final_prompt:str,
                  config: dict) -> types.GenerateContentResponse:
    """
    Calls Gemini with built-in retries and specific generation parameters.

    Retry policy (updated for google-genai, 2026-11):
    --------------------------
    Two layers:
    - SDK (client HTTP_OPTIONS, see configure_api): retries 503 only, 5 attempts,
      1s initial / x1.3 / 10s max backoff + jitter (~6–9 s of waiting), per-request
      timeout 60 s. Handles short transient blips.
    - Prefect (this decorator): retries=3 with 60/120/300 s delays. Handles 429
      (free-tier RPM sliding window) and longer outages.
    Worst case = 5 SDK requests × 4 Prefect tries = 20 requests per task
    (measured 2026-11-01 via probe_api --offline: 5 attempts in 8.6 s of
    backoff; real 503s add server latency per attempt).
    History: the old google-api-core default
    retry made ~120 requests per call in a 503 burst and used 422/500 RPD; it was
    capped at 15 s (8 attempts in 13.3 s) — numbers measured on the old SDK.
    Do not raise either layer without rerunning the probe.

    Not cached (cache_policy=NO_CACHE): every call must reach the model, since a
    reused result would skip generation while call entries and tokens assume a
    real call. The client input also can't be hashed into a Prefect cache key.

    Response schema: sent only when the strategy dict sets `json_response_schema`
    (the generation strategies in pipeline_config.py). The enrichment strategies don't set
    it, so config.get() returns None and they keep plain JSON mode: the same call serves
    every pass, and each strategy opts in.

    Args:
        client: configured genai.Client (from configure_api)
        final_prompt: The finalized prompt string
        config: A dictionary containing 'model_name', 'temperature', etc.

    # TODO (caching): chapter-major loop + chapter-first prompts would make chapter
    # text cacheable across question types. Tracer: each chapter pair is sent once
    # per type with an identical payload (11–18k tokens). Templates alone (768–1,684)
    # are all below the implicit-caching minimum, so template caching is not viable.
    # Ceiling: (k-1)/k of chapter sends cached at ~90% discount (k = question types;
    # 67% at k=3). Revisit when: moving off free tier, or full-corpus runs become
    # frequent. Requires a prompt experiment first — instruction/source ordering
    # affects output quality (see ex_primacy_bias).
    # Evidence: 1_input_template vs 3_input_cached_actual in run receipts.
    """
    logger = get_run_logger()

    # 1. Extract the model name for the general strategy config dict
    model_name = config.get('model_name')
    if not model_name:
        raise ValueError("Configuration missing required key: 'model_name'")

    # 2. Build the request config (settings that shape the output)
    gen_config = types.GenerateContentConfig(
        temperature=config.get('temperature', 0.7),
        top_p=config.get('top_p', 0.95),
        max_output_tokens=config.get('max_output_tokens', 12000),
        # None (not set) → the model's default thinking level (Flash-Lite: minimal)
        thinking_config=(types.ThinkingConfig(thinking_level=config["thinking_level"])
                     if config.get("thinking_level") else None),
        response_mime_type="application/json",
        response_schema=config.get("json_response_schema"),  # None (not set) → plain JSON mode; see docstring
    )
    # 3. Call API
    try:
        response = client.models.generate_content(
            model=model_name,
            contents=final_prompt,
            config=gen_config
        )
    except Exception as e:
        logger.error("API Call failed for %s: %s", model_name, e)
        raise
    return response

# helper to parse the json output from the API response object
def extract_json_from_response(text: str, logger = None) -> List[Dict[str, Any]]:
    """
    Parse the model's response text as JSON.

    Tries a direct parse first; if that fails, retries on the outermost [...]
    (rescues JSON wrapped in markdown or stray text).

    Raises:
        json.JSONDecodeError: if neither attempt parses (the direct-parse
            error is raised, since it describes the actual response).
        ValueError:  if the text is valid JSON but not an array of objects
            (e.g. a single object, or a list of strings), and the [...]
            rescue does not recover a list.
    """
    # 1. model mime respones works and returns correct json format (happy path)
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as e:  # not JSON
        parsed, original_error = None, e
    else:
        # happy path
        if isinstance(parsed, list) and all(isinstance(r, dict) for r in parsed):
            return parsed
        # record error that json is malformed (valid JSON, wrong shape for downstream)
        got = (f"list of {type(parsed[0]).__name__}" if isinstance(parsed, list) and parsed
               else type(parsed).__name__)
        original_error = ValueError(f"expected a JSON array of objects, got {got}")


    # 2. Fail-safe. Model returns the response in incorrect foramt (str or wrapped in md)
    #  look for json delimiters '[' and ']' and try to salvage
    try:
        start = text.find('[')  # returns -1 if not found
        end = text.rfind(']')   # returns -1 if not found

        if start != -1 and end != -1:  # make sure both delimiters exist
            json_str = text[start : end + 1]  # then parse
            result = json.loads(json_str)
            # make sure that rescued responses in the list are all dict instances
            # this avoids extracting nested lists as valid results
            if all(isinstance(r, dict) for r in result):
                if logger:
                    logger.warning("Response needed fallback extraction (fenced or wrapped JSON)")
                return result

    except json.JSONDecodeError:
        # error is discarded because failed salvage is not important
        pass

    # 3. parsing fails (rescue didn't work)
    raise original_error

# compile the Strategy (pipeline run) metadata
def create_strategy_batch_metadata(pipeline_run_id: str,  # Level 1 (pipeline run) full script
                                   batch_id: str,         # Level 2 (strategy) question type batch
                                   call_id: str,          # Level 3 (call) api call
                                   run_timestamp: str,
                                   strategy: dict,
                                   source_filenames: List[str],
                                   corpus_id: CorpusId,
                                   source_chapter_sha256: dict[str, Sha256Hex]) -> dict:
    """
    Constructs the standardized metadata object for a generation call.
    Merges static strategy config with dynamic runtime context, including corpus
    lineage (ADR-P2-027): corpus_id and the sha256 of each chapter in the call.
    """
    return{
        "identifiers": {
            "pipeline_name" : PIPELINE_ID,
            "pipeline_run_id": pipeline_run_id,     # Run: [parent] full script run
            "batch_id": batch_id,                   # Strategy: [group] question type batch
            "call_id": call_id,                     # Call: [child] specific API call
        },
        "timestamp": run_timestamp,                 # pipeline run timestamp
        # context
        "generation_strategy_version": GEN_STRATEGY_VERSION,  # static config version
        "source_files": ", ".join(source_filenames),   # call level
        "question_type": strategy.get('file_prefix'),
        "prompt_id": strategy['prompt_id'],
        "model_name": strategy['model_name'],
        # corpus lineage tracking
        "corpus_id": corpus_id,
        "source_chapter_sha256": source_chapter_sha256,
        # model hyperparameters for current batch / strategy (question type)
        "hyperparameters": {
            "temperature": strategy['temperature'],
            "top_p": strategy['top_p'],
            "max_tokens": strategy['max_output_tokens'],
        }
    }

# check if the API response is blocked or empty
def check_response_usable(response):
    """
    Determine if API response is usable or blocked / empty and
    return the appropriate diagnostics.

    Four states are considered for response (3 of them are unusable):
    - no response (prompt blocked),
    - a response whose finish reason isn’t STOP/MAX_TOKENS (output blocked:
      SAFETY, RECITATION, … etc),
    - a response with no parts (empty for another reason), or
    - usable.

    Returns:
        (usable, finish_reason, prompt_feedback). finish_reason is None when no
        candidate exists; prompt_feedback is None when the provider sent none.
    """
    # Finish reasons that can carry a usable answer. STOP = normal; MAX_TOKENS =
    # truncated — passed on so the parser classifies it (unparseable, with
    # finish_reason recording the truncation). Anything else (SAFETY, RECITATION,
    # BLOCKLIST, OTHER, unknown future values…) is treated as blocked/empty here.
    USABLE_FINISH_REASONS = {"STOP", "MAX_TOKENS"}

    candidate = response.candidates[0] if response.candidates else None
    finish_reason = (candidate.finish_reason.name
                     if candidate and candidate.finish_reason
                     else None)
    feedback = str(response.prompt_feedback) if response.prompt_feedback else None

    usable = (
        candidate is not None
        and finish_reason in USABLE_FINISH_REASONS
        and candidate.content is not None  # blocked outputs may have no content
        and bool(candidate.content.parts)  # candidate is not empty
        and bool(response.text)            # parts must include text to parse
    )
    return usable, finish_reason, feedback

# response output processing helper: calculate token counts
def calculate_token_metrics(response,
                            template_token_count: int) -> dict:
    """
    Response processing layer 2: accounting. Records a granular token breakdown
    for one LLM call from the response usage_metadata and returns the
    headline counts. Shared by generation and enrichment passes.

    Input tokens are split into two parts, because every prompt in this pipeline
    is a fixed template with variable content injected at the end:
      - template: the prompt template before injection, identical across calls
        in a pass (measured locally, passed in as `template_token_count`)
      - payload:  the injected content — chapter text for generation, the
        question batch for enrichment (derived: total input - template)

    1. Why both template and actual-cached counts are recorded:

    The caching strategy is not yet decided, and these fields are the evidence
    for it. `1_input_template` is the ceiling — tokens that *could* be cached,
    since every call in a pass shares the same template prefix.
    `3_input_cached_actual` is what the provider *did* cache and bill at the
    reduced rate. Tracer: all templates are below the implicit-caching minimum,
    so expect ~0 until prompt structure changes. Reports cache hits from
    implicit or explicit caching alike, so this accounting holds if explicit
    caching is adopted.

    2. Why thinking and residual are separated:

    `6_thinking_actual` is the API's chain-of-thought count, billed at the
    output rate. Tracer (old SDK, default thinking): hidden tokens were ~20% of
    generation and ~40% of enrichment totals — the largest controllable cost
    (experiment E4). `8_tool_use_prompt` counts tool results fed back to the
    model (0 until tools are used, E1). `7_other_processing` is the remainder;
    per the SDK's documented identity it should be 0).

    NB: experiment logs (experiments/*.yaml) use input_cached / input_uncached
    for the same template / payload split. Not provider caching.

    Args:
        response: Raw API response; read via `response.usage_metadata` (all fields
            Optional — None is read as 0).
        template_token_count: Tokens in the prompt template before injection.

    Returns:
        dict: per-call token breakdown. Keys are numbered for display order,
        not additive:

    Breakdown keys written:
        1_input_template:       template_token_count
        2_input_payload:        total input - template (floored at 0)
        3_input_cached_actual:  cached_content_token_count; a SUBSET of 1 + 2
                                (the cached portion, billed at a discount),
                                never add it on top.
        4_output_candidates:    candidates_token_count
        5_total_tokens:         total_token_count = 1 + 2 + 4 + 6 + 7 + 8
        6_thinking_actual:      thoughts_token_count
        7_other_processing:     remainder (total − prompt − candidates −
                                thoughts − tool_use). Per the SDK's documented
                                identity it should be 0; nonzero is logged as a
                                warning (the SDK is counting something not
                                tracked here). Not quarantined: a meter
                                mismatch, not a bad output.
        8_tool_use_prompt:      tool_use_prompt_token_count

    """
    logger = get_run_logger()
    # Extract raw numbers from the API
    usage = getattr(response, 'usage_metadata', None)
    api_total_input = getattr(usage, 'prompt_token_count', 0) or 0
    api_output = getattr(usage, 'candidates_token_count', 0) or 0
    api_cached = getattr(usage, 'cached_content_token_count', 0) or 0
    api_thinking     = getattr(usage, 'thoughts_token_count', 0) or 0
    api_tool_use = getattr(usage, 'tool_use_prompt_token_count', 0) or 0
    api_total = getattr(usage, 'total_token_count', 0) or 0 # total tokens

    # Calculate granular custom metrics
    # a. prompt template w/o formatting
    input_template = template_token_count
    # b.  - Generation pass: chapter_text & source_info tokens
    #     - Enrichment pass: question batch tokens
    input_payload = max(0, api_total_input - input_template)
    # c. hidden processing tokens (billed but not in input/output)
    other_processing_tokens = api_total - (api_total_input +
                                           api_output +
                                           api_thinking +
                                           api_tool_use)

    if other_processing_tokens != 0:
        logger.warning("Token breakdown has %d unexplained tokens (total %d ≠ prompt %d + "
                    "candidates %d + thoughts %d + tool_use %d)",
                    other_processing_tokens, api_total, api_total_input,
                    api_output, api_thinking, api_tool_use)

    # return breakdown as dict
    return {
        "1_input_template": input_template,
        "2_input_payload": input_payload,
        "3_input_cached_actual": api_cached,  # subset of 1+2, see docstring
        "4_output_candidates": api_output,
        "5_total_tokens": api_total,
        "6_thinking_actual": api_thinking,
        "7_other_processing": other_processing_tokens,  # expected 0, see docstring
        "8_tool_use_prompt": api_tool_use,
    }

# Convert LLM response candidates into DraftQuestion objects
# NOTE: DraftQuestion is generated at runtime (see ADR-P2-023); Pylance can't resolve
# a variable in a type expression, annotation is documentation only.
def convert_question_to_dto(question_data: Dict[str, Any]) -> DraftQuestion:  # type: ignore
    """
    Converts a raw question dictionary into a DraftQuestion DTO.
    """
    return DraftQuestion(**question_data)

# quarantine failed records for later inspection
def write_quarantine(entries: list[QuarantineEntry], run_id: str, llm_pass: str, runs_dir: Path) -> None:
    """
    One jsonl per run, appended per batch. Entries are self-describing via failure_mode.

    Quarantine is run accounting, not data (record is not rehabilitated so not read downstream),
    and instead kept with the manifest, calls and receipt for debugging and troubleshooting.

    Args:
        entries: List of dicts containing the failed records, failure type tag, and their errors.
        run_id: Identifier for this pipeline run, used in artifact filename.
        llm_pass: Which pass is writing. Supplied by the flow — the segment that
            stops one pass overwriting another's quarantine file.
        runs_dir: Where to write. A parameter so a trial run's quarantine lands
            in the trial tree with the rest of its artifacts.
    """
    logger = get_run_logger()
    if not entries:
        return  # No entries to write

    output_file = build_run_artifact_path(runs_dir,
                                          run_id,
                                          llm_pass,
                                          QUARANTINE)

    for entry in entries:
        append_jsonl(entry, output_file)

    logger.warning("Quarantined %d records to %s", len(entries), output_file)


def shuffle_mcq_options(options: list[str], seed: str) -> list[str]:
    """
    Randomly rearrange the generated mcq_options list. Experimental
    runs showed that model can have a bias in positioning the correct
    answre within the list.

    The same seed always gives the same order. Returns a new list; the
    input is not changed.
    """
    return random.Random(seed).sample(options,k=len(options))


def quote_is_oversized(quote:Any)->bool:
    """
    Check if the source quote is longer than MAX_SOURCE_QUOTE_CHARS.
    This indicates a runaway quote where the LLM copied more text
    then what is needed for the record.

    Only a str is checked; anything else returns False so DraftQuestion rejects it
    (dto_construction) instead of this check crashing the call.
    """
    return isinstance(quote,str) and len(quote) > MAX_SOURCE_QUOTE_CHARS

# response output helper: parse output and json output from the API call (helper)
def process_and_save_response(run_id: str, batch_id: str, call_id: str, llm_pass: str,
                              parsed_response: List[Dict[str,Any]],
                              output_file: Path,
                              full_metadata: Dict[str,Any],
                              finish_reason,
                              logger
                              ) -> Tuple[List[DraftQuestion], List[QuarantineEntry], int]:
    """
    Response processing layer 3: core logic. Adds run/call metadata to each parsed
    question (ids, model, prompt and pipeline versions, corpus lineage), and saves
    each record to disk. MCQ options are shuffled before saving (shuffle_mcq_options).

    Single candidate by design: tested candidate_count > 1 for variety;
    additional candidates were mostly repeats with marginal new questions,
    at proportional extra output-token cost.

    Returns:
        Tuple[list[DraftQuestion], list[QuarantineEntry], int]: the generated draft DTOs,
        the quarantine entries for this call, and the number of questions parsed from
        the response (before dto construction).

    # TODO (refactor): run_id / batch_id / call_id duplicate full_metadata["identifiers"]
    # (pipeline_run_id, batch_id, call_id) — two sources for the same IDs. Keep
    # full_metadata as the single source (needed for stamping anyway) and drop the
    # separate parameters.
    """
    draft_questions = []
    quarantine = []
    generated = len(parsed_response)

    try:
        # write one record at a time to file and DTO so records from partial pipeline runs
        # still saved.
        with open(output_file, 'a', encoding='utf-8') as f:

            # write question data with full metadata to file (make sure they are standalone)
            for q_idx, question_data in enumerate(parsed_response):
                # 0. Generate Deterministic ID
                # Format: {run_id}_{batch_id}_{call_id}_{question_index}
                # Example: "run20251224_x9z_batch_MCQ_Generation_a7b2_call_e5f6_0_0"
                # -> long for data quality tracking
                unique_id = f"{run_id}_{batch_id}_{call_id}_{q_idx}"

                # 1. Identity: track exactly where the question came from
                question_data['syn_id'] = unique_id
                question_data['question_source'] = QuestionSource.SYNTHETIC.value

                # 2. Context: inject the full run/call metadata
                question_data['generation_model'] = full_metadata.get('model_name')
                question_data['timestamp'] = full_metadata.get('timestamp')
                question_data['generation_prompt_version'] = full_metadata.get('prompt_id')
                question_data['generation_pipeline_id'] = full_metadata['identifiers'].get(
                    'pipeline_name')
                question_data['generation_strategy_version'] = full_metadata.get(
                    'generation_strategy_version')
                # Lineage (ADR-P2-027): certified corpus + sha256 of each chapter in this call
                question_data['corpus_id'] = full_metadata.get('corpus_id')
                question_data['source_chapter_sha256'] = full_metadata.get('source_chapter_sha256')

                # Schema truncation guard (see quote_looks_truncated)
                if quote_looks_truncated(question_data.get("source_quote")):
                    entry = build_quarantine_entry(
                        run_id=run_id,
                        call_id=call_id,
                        question_type=full_metadata['question_type'],
                        llm_pass=llm_pass,
                        error="source_quote ends mid-clause (looks truncated)",
                        failure_mode=FailureMode.TRUNCATED_QUOTE,
                        raw_record=question_data,
                        record_ids=[unique_id],
                        finish_reason=finish_reason,
                        )
                    quarantine.append(entry)
                    logger.warning("[call id: %s] %s: source_quote looks truncated, quarantined",
                                   call_id, unique_id)
                    continue

                if quote_is_oversized(question_data.get("source_quote")):
                    entry = build_quarantine_entry(
                        run_id=run_id,
                        call_id=call_id,
                        question_type=full_metadata['question_type'],
                        llm_pass=llm_pass,
                        error="source_quote length exceeds the max length threshold",
                        failure_mode=FailureMode.OVERSIZED_QUOTE,
                        raw_record=question_data,
                        record_ids=[unique_id],
                        finish_reason=finish_reason,
                        )
                    quarantine.append(entry)
                    logger.warning("[call id: %s] %s: source_quote is oversized (%s chars, limit %s)",
                                    call_id, unique_id,
                                    len(question_data["source_quote"]),
                                    MAX_SOURCE_QUOTE_CHARS)
                    continue

                # MCQ: shuffle the options, seeded with syn_id - each record has own order and
                #      the shuffling is reproducible.
                if isinstance(question_data.get('mcq_options'), list):
                    question_data["mcq_options"] = shuffle_mcq_options(
                        question_data["mcq_options"], unique_id)

                try:
                    # 3. Create DTO
                    draft = convert_question_to_dto(question_data)
                    # 4. Persistence: Write to JSONL
                    f.write(json.dumps(question_data) + "\n")
                    # so written and dto match
                    draft_questions.append(draft)

                # invalid question structure (e.g. missing required fields, wrong types)
                # will be caught here
                except ValidationError as e:
                    entry = build_quarantine_entry(
                        run_id = run_id,
                        call_id = call_id,
                        question_type = full_metadata['question_type'],
                        llm_pass = llm_pass,
                        error= e,
                        failure_mode=FailureMode.DTO_CONSTRUCTION,
                        raw_record = question_data,
                        record_ids= [unique_id],
                        finish_reason=finish_reason,
                        )
                    quarantine.append(entry)
                    continue

    # Specific error handling
    except (json.JSONDecodeError, KeyError, TypeError, AttributeError) as e:
        logger.error("[call id: %s] Data Error processing Response: %s", call_id, e)

    except OSError as e:
        logger.error("[call id: %s] File System Error saving Response: %s", call_id, e)

    except Exception as e:  # pylint: disable=broad-exception-caught
        logger.error("[call id: %s] 💥 Critical Unexpected Error on Response: %s",
                        call_id, e)

    return draft_questions, quarantine, generated

# placeholder for cost esmtimate helper if needed for later dataset expansion
def estimate_run_cost(run_receipt: Path) -> float:
    """
    Placeholder for cost estimation.
    Currently returns $0.00 for Free Tier runs.

    Reads the receipt's token totals rather than taking counts, so cost is
    computed from what was actually recorded. Thinking tokens bill at the
    output rate, and cached input bills at a reduced rate — both are in the
    breakdown, so the estimate can reflect them when pricing is filled in.

    Future Logic (Pay-As-You-Go): UPDATE to most recent costs
    - Pro: ~$3.50 / 1M input, ~$10.50 / 1M output
    - Flash: ~$0.35 / 1M input, ~$1.05 / 1M output
    """
    # Silence linter warnings for unused args (placeholder logic)
    # TODO:(cost): placeholder while on the free tier. When pricing is needed:
    #   - compute from the receipt's token breakdown, not raw in/out counts —
    #     thinking tokens (6_thinking_actual) bill at the output rate, and cached
    #     input (3_input_cached_actual) bills at ~10% of standard input
    #   - pricing is per model, so read actuals["models_used"]; a run can use more
    #     than one
    #   - decide where it lives: computing it in save_run_completion and storing it
    #     as an actual makes cost comparable across runs and keeps the report a
    #     pure projection. Computing it at report time keeps zeros out of every
    #     receipt while the tier is free. Receipt is probably right once pricing
    #     is real.
    # ... calculation logic ...

    return 0.0

# helpers for save_run_completion task
def _aggregate_generation(ok_calls: list[dict], quarantine_totals: Counter) -> dict:
    """Generation identity (invariant): generated = written + rejected (no input set)."""
    generated = sum(c.get("records_generated") or 0 for c in ok_calls)
    written = sum(c["records_written"] for c in ok_calls)
    rejected = sum(quarantine_totals.values())
    return {
        "records_generated": generated,
        "records_sent": None,
        "records_written": written,
        "records_rejected": rejected,
        "batch_loss_count": None,
        "batch_loss_by_cause": None,
        "record_accounting_consistent": generated == written + rejected,
        "rejection_rate": rejected / generated if generated else None,
    }

def _aggregate_enrichment(calls: list[dict], ok_calls: list[dict]) -> dict:
    """Enrichment identity (invariant): sent = written + rejected + batch_loss_count."""
    batch_loss_by_cause = Counter()
    for c in calls:
        if c["failure_mode"]:
            batch_loss_by_cause[c["failure_mode"]] += c.get("records_sent", 0)
    batch_loss = sum(batch_loss_by_cause.values())
    sent = sum(c.get("records_sent", 0) for c in calls)
    written = sum(c["records_written"] for c in ok_calls)
    rejected = sum(c["records_sent"] - c["records_written"] for c in ok_calls)
    returned = sent - batch_loss          # records that came back = written + rejected
    return {
        "records_generated": None,
        "records_sent": sent,
        "records_written": written,
        "records_rejected": rejected,
        "batch_loss_count": batch_loss,
        "batch_loss_by_cause": dict(batch_loss_by_cause),
        "record_accounting_consistent": sent == written + rejected + batch_loss,
        "rejection_rate": rejected / returned if returned else None,
    }

def _by_question_type(calls: list[dict], is_generation: bool) -> dict:
    """Per question type: calls, failed, (generated), written, rejected."""
    by_type = {}
    for c in calls:
        t = by_type.setdefault(c["question_type"], Counter())
        t["calls"] += 1
        if c["failure_mode"]:
            t["failed"] += 1
            continue
        t["written"] += c["records_written"]
        t["rejected"] += sum((c.get("quarantined") or {}).values())
        if is_generation:
            t["generated"] += c.get("records_generated") or 0
    return {k: dict(v) for k, v in by_type.items()}


def _call_loss_row(call_entry: dict, is_gen: bool) -> dict | None:
    """
    Helper for `save_run_completion`: one row of the "calls needing attention"
    table, for a call that lost output.

    Used for troubleshooting and targeted re-runs. The report's totals say how much
    was lost; this row says where (which call, chapters or chunk) and why, so a
    failure can be traced and the affected calls re-run. Stored as data, not
    display text, so a future automated re-run can read it from the receipt.

    Two kinds of loss, checked in this order so they are exclusive:
      - Call level (`failure_mode` set): nothing came back.
          cause  = the failure mode
          lost / out_of = records_sent (enrichment); None (generation, which has
          no input record count; the model decides how many questions to write).
          For generation, `location` already names the chapters that got no
          questions of this type.
      - Record level (records came back, some were rejected):
          cause  = `quarantined`, rejected counts by failure mode
          lost   = total rejected
          out_of = records returned: records_generated (generation) or
                   records_sent (enrichment)

    A call that lost nothing returns None.

    Note:
        A successful generation call where one chapter of its batch got no
        questions loses nothing, so it never appears here. See backlog:
        per-chapter coverage by question type.

    Args:
        call_entry: One call entry from the calls file, as a dict
            (GenerationCallEntry or EnrichmentCallEntry shape).
        is_gen: True for the generation pass; picks the location and count fields.

    Returns:
        A dict with call_id, question_type, location (source_files for
        generation, chunk_index for enrichment), cause, lost, out_of; or None.
    """
    location = call_entry['source_files'] if is_gen else call_entry['chunk_index']
    # common fields to all records
    row = {
        'call_id': call_entry["call_id"],
        'question_type': call_entry["question_type"],
        'location': location,
        }

    # failure is at call level
    if call_entry["failure_mode"]:
        row.update({
            'cause': call_entry["failure_mode"],
            'lost': None if is_gen else call_entry['records_sent'],
            'out_of': None if is_gen else call_entry['records_sent'],
        })
        return row

    if not call_entry["quarantined"]:
        return None

    # failure at record-level
    row.update({
        'cause': call_entry['quarantined'],
        'lost': sum(call_entry["quarantined"].values()),
        'out_of': call_entry['records_generated'] if is_gen else call_entry["records_sent"],
        })
    return row


# question_type is str, not QuestionType: call entries are read back from JSON as
# plain strings, and the flow's keys come from config['file_prefix']
def _strategy_stop_row(question_type: str,
                       chapters_not_attempted: list[str],
                       calls: list[dict]) -> StrategyStop:
    """
    Helper for `save_run_completion`: the receipt entry for one question type the
    circuit breaker stopped.

    Used for troubleshooting and re-runs. The calls needing attention show the
    failed calls; this shows what never ran, and whether the failures were one
    systematic cause (e.g. 5 x transport_failure from an exhausted quota) or a mix
    (pointing at the prompt or model for this type).

    The flow supplies the chapters it never attempted (only the flow knows it
    stopped). The streak is derived from the calls file: after the breaker trips,
    that type makes no more calls, so its last MAX_FAILURES call entries are the
    streak. Each is labelled by cause: its failure_mode, or "all_rejected" for a
    call that succeeded but kept no records. `StrategyStop` checks the counts sum
    to MAX_FAILURES.

    Args:
        question_type: The stopped question type (call entry `question_type`).
        chapters_not_attempted: Chapter file names the flow never sent for it.
        calls: All call entries of the pass, in file (call) order, as dicts.

    Returns:
        StrategyStop with the chapters not attempted, the streak's causes, and
        the limit in force.
    """
    type_calls = [c for c in calls if c["question_type"] == question_type]
    streak = type_calls[-MAX_FAILURES:]
    # every call in the streak saved nothing (the breaker only trips on an unbroken
    # run of such calls), so it either failed or was all-rejected
    streak_causes = Counter(
        c["failure_mode"] if c["failure_mode"] else "all_rejected"
        for c in streak
    )
    return StrategyStop(
        chapters_not_attempted=chapters_not_attempted,
        failure_streak=dict(streak_causes),
        max_failures=MAX_FAILURES
    )


# run level summary of calls and records + checking invariant identities.
@task
def save_run_completion(pipeline_id: str, run_id: str, llm_pass: str, status: PassStatus,
                        calls_file: Path, runs_dir:Path,
                        strategy_stopped_chapters: dict[str, list[str]]| None = None
                        ) -> Path:
    """
    Write the run receipt (SOT for LLM pass completion within run).
    A JSON record of one completed LLM pass — generation / enrichment
    strategy (what ran and under what settings), token counts (cost
    approximation), and status (success, partial, or failure).

    Full run-level traceability / reproducibility:
    - run_manifest (what was planned, written before execution)
    - questions jsonl (the DTOs produced, one record per line)
    - quarantine jsonl (one entry per failed call or rejected record)
    - calls jsonl (one accounting line per API call)
    - run_receipt *here* (summary of one LLM pass: settings, totals,
        status)
    - log file (narrative of the run, per call)
    - run report (derived view of the receipt; not a source of record)

    Each LLM pass within a run produces a receipt (e.g. generation, lexical
    enrichment, semantic enrichment). All passes of a run share a run_id,
    so the full end-to-end picture is assembled by globbing that id (no single
    document reports the whole execution).

    Shared by generation and enrichment passes, defined by the `llm_pass` argument
    from the orchestrator. The per-call records live in `calls_file`, appended
    during the run; this method writes the run-level summary (identity, status,
    context, totals —> record counts, tokens, and failures by mode), the calls
    needing attention (one row per call that lost output, for troubleshooting
    and re-runs; see `_call_loss_row`), strategy stops (causes and unattempted
    chapters for a given question type where the circuit breaker stopped the
    question type), and a pointer back to the records file. Deriving rather than
    accepting totals means the two levels (record files and receipt) cannot disagree.

    Receipts are never migrated, so call entries on disk span code versions:
    fields added after the first format are read with `.get()`, fields present
    from the start with `[]`, where a missing key is a bug.

    Two failure groups, counted separately because they point to different fixes:
    - Group 1, failed calls (call level): no records came back (transport,
      no_candidates, unparseable, empty_result, id_mismatch failure modes). Each
      writes one quarantine-file entry (the evidence) and is counted in `failed_calls`
      by mode. Points at the API, quota or response format.
    - Group 2, rejected records (record level): the call succeeded but individual
      records failed DTO construction. Each writes one quarantine-file entry and is
      counted in the call entry's `quarantined` (summed here by cause). Points at
      the prompt or the DTO.
    NB the quarantine *file* holds both groups; the `quarantined` *counts* are
    record level only (None on failed calls).

    Record accounting (one identity per pass, built from the quantity each pass knows):
    - generation — no input set; the model decides the yield:
        records_generated = records_written + records_rejected
      A failed call loses no records (none existed yet); it shows in failed_calls.
    - enrichment — a known input set is sent:
        records_sent = records_written + records_rejected + batch_loss_count
      batch_loss_count = records sent on calls that failed (group 1).
    Computed by `_aggregate_generation` / `_aggregate_enrichment` (pure functions:
    call entries in, accounting fields out; both return the same keys, None where
    a key doesn't apply). `record_accounting_consistent` cross-checks the saved
    call entries against the identity; the flow separately compares these saved
    totals with its in-memory totals.

    Args:
        pipeline_id: Versioned identifier for the pipeline code that ran.
        run_id: Run identifier.
        llm_pass: e.g. "generation", "lex_enrichment", "semantic_enrichment".
        status: PassStatus: did the pass do what it planned? Written to the receipt
            as its string value. The two kinds of pass judge that differently, on purpose:
            - generation has no input set (the model decides how many questions to
              write), so rejected records are normal yield, not a shortfall:
              SUCCESS: questions saved and every planned call made;
              PARTIAL: questions saved, but the circuit breaker stopped a question type;
              FAILED:  no questions saved.
            - enrichment has a known input set (every question sent should come back),
              so any loss is a shortfall:
              SUCCESS: every question came back;
              PARTIAL: some were lost (rejected records, or a batch whose call failed);
              FAILED:  none came back.
            No loss threshold yet; an acceptable-loss rate could relax enrichment's
            PARTIAL later, once runs show what normal loss looks like.
        calls_file: Path to the file containing API call records.
        runs_dir: Path to the where the run receipts are to be stored.
        strategy_stopped_chapters: question type → chapter names never attempted
            (generation only; None for passes without a circuit breaker) because
            of pipeline circuit breaker. generation only; question type → chapter
            names not attempted; None for passes without a circuit breaker
    Returns:
        file_path for run receipt
    """
    logger = get_run_logger()
    is_generation = llm_pass == LLM_PASS_GEN

    # read the call entries this run appended during execution
    # A run that made no successful calls leaves no calls file — a circuit-breaker
    # abort, or every call raising. That is a legitimate failed run and still gets
    # a receipt, with zeroed actuals, rather than crashing at closeout.
    calls = []
    if calls_file.exists():
        with open(calls_file, "r", encoding="utf-8") as f:
            calls = [json.loads(line) for line in f if line.strip()]

    # Calculate run-total metrics from each llm call record
    token_totals ={}
    for c in calls:
        for key, value in c["tokens"].items():
            token_totals[key] = token_totals.get(key, 0) + value

    # Calculate the total number of records quarantined within the LLM pass
    # by failure cause
    quarantine_totals = Counter()
    for c in calls:
        # # None on failed calls; "or {}" skips them and not reported by Counter
        quarantine_totals.update(c.get("quarantined") or {})
    failed_calls = Counter(c["failure_mode"] for c in calls if c["failure_mode"])
    ok_calls = [c for c in calls if not c["failure_mode"]]

    # Record accounting. Aggregate call entry counts across successful and failed calls
    # for troubleshooting
    accounting = (_aggregate_generation(ok_calls, quarantine_totals) if is_generation
                  else _aggregate_enrichment(calls, ok_calls))
    if not accounting["record_accounting_consistent"]:
        logger.warning("Record accounting mismatch (%s): %s", llm_pass, accounting)

    # identify causes for call losses in run for troubleshooting and reruns:
    rows = (_call_loss_row(c, is_generation) for c in calls)
    calls_needing_attention = [r for r in rows if r is not None]

    # create the strategy stop dto in case of strategy circuit breaker
    # for gen pipeline
    stop_details = (None if strategy_stopped_chapters is None
                else {qtype: _strategy_stop_row(qtype, chapters, calls).model_dump()
                      for qtype, chapters in strategy_stopped_chapters.items()})

    # create run reciept
    completion_data = {
        "pipeline_id": pipeline_id,
        "run_id": run_id,
        "llm_pass": llm_pass,
        "status": status.value,
        "timestamp_end": datetime.now(timezone.utc).isoformat(),
        "calls_file": calls_file.name,
        "actuals": {
            "api_calls": len(calls),
            "strategies_run": sorted({c["question_type"] for c in calls}),
            "models_used": sorted({c["model"] for c in calls}),
            # chapters apply to generation only; None for enrichment
            "chapters_processed": (
                sum(c.get("chapter_count", 0) for c in calls) if is_generation else None
            ),
            # output keys unchanged for now; renamed with the rest when the
            # receipt becomes a model (see core/telemetry.py)
            "tokens": token_totals,
            "quarantined": dict(quarantine_totals),  # Counter obj -> dict
            "failed_calls": dict(failed_calls),
            "calls_failed": sum(failed_calls.values()),
            "all_rejected_calls": sum(1 for c in ok_calls if c.get("all_rejected")),
            "by_question_type": _by_question_type(calls, is_generation),
            "calls_needing_attention": calls_needing_attention,
            # pass-specific accounting (same keys for both passes; None where a
            # key doesn't apply): records_generated/sent/written/rejected,
            # batch_loss_*, rejection_rate, record_accounting_consistent
            **accounting,
            # per stopped question type: chapters not attempted + failure streak
            "strategy_stops": stop_details,
        },
    }

    # Save in the same logs folder with standardized name
    file_path = build_run_artifact_path(runs_dir, run_id, llm_pass, RECEIPT)
    with open(file_path, 'w', encoding='utf-8') as f:
        json.dump(completion_data, f, indent=2)

    logger.info("🏁 Run receipt saved to: %s", file_path)
    return file_path

# create markdown rows for display table
def render_markdown_rows(rows:List[Tuple[str,Any]]) -> str:
    """
    Render label/value pairs as markdown table rows.

    Keeps the pipe syntax in one place so a formatting error cannot hide in
    one row of many. The caller supplies the header and separator.
    """
    return "\n".join(f"| **{label}** | {value}" for label, value in rows)

# create a full markdown table (header + separator + rows) for multi-column data
def render_markdown_table(headers: List[str], rows: List[List[Any]]) -> str:
    """
    Render a multi-column markdown table, header and separator included.

    Companion to `render_markdown_rows` (label/value pairs): use this when each
    row has several columns, e.g. the per-question-type breakdown. The first
    column is left-aligned (labels), the rest right-aligned (counts).
    """
    head = "| " + " | ".join(headers) + " |"
    sep = "|:---|" + "---:|" * (len(headers) - 1)
    body = "\n".join("| " + " | ".join(str(v) for v in row) + " |" for row in rows)
    return "\n".join([head, sep, body])

def format_counts(counts: dict | None) -> str:
    """Format a count dict as 'key: n, key: n' for the report; 'none' if empty or None."""
    return ", ".join(f"{k}: {v}" for k, v in counts.items()) if counts else "none"

def _chapters_cell(chapters: list[str]) -> str:
    """Count plus first and last chapter, e.g. '12 (chapter_11.txt … chapter_22.txt)'."""
    if len(chapters) == 1:
        return f"1 ({chapters[0]})"
    return f"{len(chapters)} ({chapters[0]} … {chapters[-1]})"

# generate a completion report
@task
def create_run_report(receipt_path: Path, output_root: Path):
    """
    Render a markdown summary of one completed LLM pass and publish it to the
    Prefect UI and the terminal.

    A projection of the run receipt: everything shown is read from the receipt
    file, never from in-memory run state. That means the report can only show
    what was actually recorded, and a report can be rendered for any past run
    from its receipt alone.

    Shared by generation and enrichment passes — the receipt's shape is the
    same for all three, so one report serves them all.

    Args:
        receipt_path: the receipt written by save_run_completion.
        output_root: where this pass wrote its question jsonl files, shown in
            the report so a reader can find them.
    """
    logger = get_run_logger()
    # create relative path for output artifacts in the report (for clarity)
    rel = output_root.relative_to(nb_cfg.PROJECT_ROOT)

    # 1. read from saved run report (SOT)
    with open(receipt_path, "r", encoding='utf-8') as f:
        receipt = json.load(f)

    actuals = receipt['actuals']
    tokens = actuals['tokens']
    run_id = receipt['run_id']
    pipeline_id = receipt['pipeline_id']
    llm_pass = receipt['llm_pass']
    # .get(): the receipt's fields can change as the pipeline grows. A receipt can drift,
    # with new fields that older receipts won't have; this field then reads as an empty
    # list ("No calls lost records.") instead of raising KeyError
    calls_needing_attention = actuals.get("calls_needing_attention", [])
    strategy_stops = actuals.get("strategy_stops")

    # 2. Build the Markdown Report
    #    gather metrics for rendering
    global_metrics = [
        ('Run ID', f"{run_id}" ),
        ('Pipeline ID', f"{pipeline_id}"),
        ('Status',receipt['status'] ),
        ('Completed', receipt['timestamp_end'] ),
        ('Strategies run', ", ".join(actuals['strategies_run']) ),
        ('Models Active', ", ".join(actuals['models_used']) ),
    ]
    #   chapters apply to generation only; shown as n/a for other passes
    if actuals["chapters_processed"] is None:
        global_metrics.append(("Chapters Processed", "n/a (no chapters in this pass)"))
    else:
        global_metrics.append(("Chapters Processed", actuals["chapters_processed"]))

    gen = actuals.get("records_generated") is not None
    rate = actuals.get("rejection_rate")

    summary_rows = [
        ('API calls (total)', actuals['api_calls']),
        ('Calls failed', actuals['calls_failed']),
        ('Questions saved', f"**{actuals['records_written']}**"),
        ('Input tokens',
         f"{tokens.get('1_input_template', 0) + tokens.get('2_input_payload', 0):,}"),
        ('↳ of which cached', f"{tokens.get('3_input_cached_actual', 0):,}"),
        ('Output tokens', f"{tokens.get('4_output_candidates', 0):,}"),
        ('Thinking tokens', f"{tokens.get('6_thinking_actual', 0):,}"),
        ('Tool use prompt tokens', f"{tokens.get('8_tool_use_prompt', 0):,}"),
        ('Other processing tokens (expected 0)', f"{tokens.get('7_other_processing', 0):,}"),
        ('Total tokens', f"**{tokens.get('5_total_tokens', 0):,}**"),
    ]

    na_no_input = "n/a (no input set in this pass)"
    failure_rows = [
        ('Failed calls by mode', format_counts(actuals['failed_calls'])),
        ('Batch loss count',
         na_no_input if gen else actuals['batch_loss_count']),
        ('Batch loss by cause',
         na_no_input if gen else format_counts(actuals['batch_loss_by_cause'])),
    ]

    rejection_rows = [
        ('Records generated' if gen else 'Records sent',
         actuals['records_generated'] if gen else actuals['records_sent']),
        ('Records written', actuals['records_written']),
        ('Records rejected', actuals['records_rejected']),
        ('Rejected by cause', format_counts(actuals['quarantined'])),
        ('Rejection rate', f"{rate:.0%}" if rate is not None else "n/a"),
        ('All-rejected calls', actuals['all_rejected_calls']),
        ('Record accounting consistent', actuals['record_accounting_consistent']),
    ]

    type_headers = (["Type", "Calls", "Failed"]
                    + (["Generated"] if gen else [])
                    + ["Written", "Rejected"])
    type_rows = [
        [t, v.get("calls", 0), v.get("failed", 0)]
        + ([v.get("generated", 0)] if gen else [])
        + [v.get("written", 0), v.get("rejected", 0)]
        for t, v in sorted(actuals["by_question_type"].items())
    ]

    calls_needing_attention_headers = ['Call', 'Type', "Chapters" if gen else "Chunk",
                                        'Lost', 'Cause']
    calls_needing_attention_rows = [
        [r["call_id"],
         r["question_type"],
         # list of files vs chunk index
         ", ".join(r["location"]) if gen else r["location"],
         # failed gen call: no count
         "—" if r["lost"] is None else f"{r['lost']} / {r['out_of']}",
         format_counts(r["cause"]) if isinstance(r["cause"], dict) else r["cause"]]
         for r in calls_needing_attention
    ]
    calls_needing_attention_table = (
        render_markdown_table(calls_needing_attention_headers, calls_needing_attention_rows)
        if calls_needing_attention_rows else "No calls lost records."
    )

    # generation pipeline strategy stops
    # (circuit breaker: after MAX_FAILURES x consecutive unsucessful calls)
    stops_headers = ["Type", "Chapters not attempted", "Failure streak", "Limit"]

    # enrichment: no circuit breaker
    if strategy_stops is None:
        strategy_stops_table = "Not applicable: this pass has no circuit breaker."
    # generation: breaker never tripped
    elif not strategy_stops:
        strategy_stops_table = "No question types stopped early."
    # generation: one row per stopped type
    else:
        stops_rows = [
            [qtype,
             _chapters_cell(stop["chapters_not_attempted"]),
             format_counts(stop["failure_streak"])]
            for qtype, stop in sorted(strategy_stops.items())
            ]
        strategy_stops_table = render_markdown_table(stops_headers, stops_rows)

    report = f"""
# 🧙‍♂️ Harry Potter Trivia: {llm_pass.replace("_", " ").title()} Pass Report

| **Global Metric** | **Value** |
|:---|---:|
{render_markdown_rows(global_metrics)}

## 📊 Summary
*Calls made, questions saved, and token use for this pass.*

| Resource | Count |
|:---|---:|
{render_markdown_rows(summary_rows)}

## ⛔ Failed calls
*Calls where nothing came back (API error, blocked, unparseable or empty response).*

| Metric | Value |
|:---|---:|
{render_markdown_rows(failure_rows)}

## 🧪 Rejections
*Records that came back but failed validation, and the rejection rate.*

| Metric | Value |
|:---|---:|
{render_markdown_rows(rejection_rows)}

## 🗂️ By question type
*Calls and records for each question type.*

{render_markdown_table(type_headers, type_rows)}

## 🔎 Calls needing attention
*Each call that lost output: where it came from and why. For troubleshooting and re-runs.*

{calls_needing_attention_table}

## 🛑 Strategy stops
*Question types the circuit breaker stopped early, and the chapters never attempted.*

{strategy_stops_table}

## 📂 Output Artifacts
*Locations of this pass's files.*

Questions: `{rel}/` (filenames start with `{run_id}_`)
Call log: `{receipt['calls_file']}`
Receipt: `{receipt_path.name}`
"""
    # 4.1. Create Prefect Artificat for dashboard
    create_markdown_artifact(
        key=f"report-{run_id}-{llm_pass}".replace("_", "-").lower(),
        markdown=report,
        description=f"Run summary: {run_id} / {llm_pass}"
        )

    # 4.2. Also publish report to console (Teriminal or not) using Rich
    console = Console()
    console.print("\n")
    console.print(Markdown(report))
    console.print("\n")

    # 5. Log to console
    logger.info("📝 Report created for %s: %s questions saved",
                llm_pass, actuals["records_written"])

## ORCHESTRATOR

@flow(name="Generation Pass")
def generation_pass(run_id: str,
                    target_books: List[Book],
                    target_chapters: Optional[List[int]] = None,
                    tasks_to_run: Optional[List[str]] = None,
                    chapter_limit: Optional[int] = None,
                    batch_size: int =DEFAULT_BATCH_SIZE,
                    runs_dir: Path = RUNS_DIR,
                    output_dir: Path = OUTPUT_DIR,
                    manifests_dir: Path = MANIFESTS_DIR,
                    ) -> PassResult:
    """
   Orchestrates the full generation lifecycle: Initialization -> Manifest -> Batched
   Execution -> Reporting.

    Args:
        run_id (str): Unique identifier for this run.
        target_books (List[Book]): The specific books to process.
        target_chapters (List[int], optional): Specific chapter numbers to target (e.g., `[1, 5]`).
        tasks_to_run (List[str], optional): Specific strategies to execute (e.g.
            `["MCQ_Generation"]`). Defaults to ALL strategies if None.
        chapter_limit (int, optional): Caps the number of chapters processed (useful for pilots).
        batch_size (int, default=DEFAULT_BATCH_SIZE): Source files per API call.
            * **Default (1):** each chapter gets its own 4-6 questions per type.
              With more chapters in a call, they share that call's questions, and
              the thinner chapters get few or none (ADR-P2-028).
            * Question quality also degrades with more source text per call, a
              finding from prompt experimentation, not a token limit.
            * **Higher (10+):** For short thematic excerpts, on the assumption
              that what matters is total text rather than file count.
              NOTE: The pipeline supports this but it has not been run — the workable
              limit for excerpts is unconfirmed.
        runs_dir (Path, default=RUNS_DIR): Directory for run artifacts (receipts, calls, quarantine).
        output_dir (Path, default=OUTPUT_DIR): Directory for generated question files.
        manifests_dir (Path, default=MANIFESTS_DIR): Directory for run manifests.

    Returns:
        PassResult:
            llm_pass: "generation".
            status: PassStatus. FAILED if no questions were saved; PARTIAL if the
                circuit breaker stopped a question type; otherwise SUCCESS. Rejected
                records don't change it (definitions: save_run_completion).
            questions: the DraftQuestions written, input for lexical enrichment.
            receipt_path: this pass's run receipt (full accounting).

    Examples:
        >>> # 0. Start the run (one per run: start a new one before each example)
        >>> run_id, _ = start_run(is_trial = False, logs_dir = LOGS_DIR)
        >>> # 1. Standard Full Run
        >>> generation_pass(run_id=run_id, target_books=[Book.BOOK_3])
        >>> # 2. Surgical Canary Run (Specific Chapters)
        >>> generation_pass(run_id=run_id, target_books=[Book.BOOK_3], target_chapters=[15, 16])
        >>> # 3. Thematic Run (High Throughput)
        >>> generation_pass(run_id=run_id, target_books=[Book.THEME_DOBBY], batch_size=10)

    -----
    # TODO (caching): chapter-major loop + chapter-first prompts would make chapter
    # text cacheable across question types. Tracer: each chapter pair is sent once
    # per type, identical payload (11–18k tokens). Templates alone (768–1,684) are
    # all below the implicit-caching minimum, so template caching is not viable.
    # Ceiling: (k-1)/k of chapter sends cached at ~90% discount (k = question types;
    # 67% at k=3). Revisit when: moving off free tier, or full-corpus runs become
    # frequent. Requires a prompt experiment first — instruction/source ordering
    # affects output quality (see ex_primacy_bias).
    """
    ## A. INITIALIZATION (PASS LEVEL)
    # A.1: generate identifiers
    pipeline_id = PIPELINE_ID
    run_timestamp = datetime.now(timezone.utc).isoformat()
    llm_pass = LLM_PASS_GEN

    # A.2: Deterimine the specific run strategy (if filtered):
    active_strategy = filter_strategy(GENERATION_STRATEGY, tasks_to_run)
    # fail fast: an empty strategy produces no calls, no calls file, and a
    # confusing crash at closeout rather than here
    if not active_strategy:
        raise ValueError(
            f"No strategies to run. Filter {tasks_to_run} matched nothing. "
            f"Available: {[c['task_name'] for c in GENERATION_STRATEGY]}"
        )

    # A.3.1: calls file and the pass's run logger
    calls_file = build_run_artifact_path(runs_dir, run_id, LLM_PASS_GEN, CALLS)
    # A.3.2: Initialize logger and print initiation messages
    base_logger = get_run_logger()
    # Add run_id as 'Trace' id to logger messages
    extra_context = {'run_id': run_id}
    logger = logging.LoggerAdapter(base_logger, extra_context)
    logger.info("🚀 Starting generation pass: %s", run_id)

    # A.4: distinguish between a book vs. thematic run
    # target_folder is the ONE source folder for this run (books: the certified corpus
    # folder, which holds corpus_record.json): get_chapters reads from it and preflight
    # verifies it — pass the same value to both, never build a second path
    target_folder = determine_target_folder(target_books)
    if target_folder == nb_cfg.THEMES_DIR:
        logger.info("Thematic Run detected. Switching source to: %s", target_folder)

    # A.5: Retrieve chapter files and run scope
    # A.5.1: Retrieve list of required run chapter paths
    chapter_file_paths = get_chapters(target_books,
                                      target_book_folder=target_folder,
                                      chapter_filter=target_chapters,
                                      chapter_limit=chapter_limit)
    # A.5.2: Check if the run is on full_book or partial_pilot
    run_scope =  get_run_scope(chapter_limit, target_chapters)
    # A.5.3: log special case if chapter limits applied (e.g. demo, troubleshooting)
    if chapter_limit:
        logger.warning("🛑 Processing Cap Applied: Limiting execution to %s chapters.",
                       chapter_limit)

    # A.5.4: Preflight (corpus trust boundary, ADR-P2-026): the chapters this run reads must be
    # the certified bytes. Raises ValueError on any problem: the run stops here, before any
    # API setup or manifest, and the error is logged by the crash handler (terminal + run log).
    preflight_result = run_preflight(target_folder, chapter_file_paths)
    logger.info("✅ Preflight passed: certified corpus %s, %d chapter(s) verified",
                preflight_result.corpus_id, len(chapter_file_paths))

    # A.6: Instantiate client object and configure the pipeline API
    client = configure_api(CONFIG_PATH)

    # A.7: Create and save the run manifest (= plan for this run)
    save_run_manifest(run_id,
                      pipeline_id,
                      active_strategy,
                      LLM_PASS_GEN,
                      target_books,
                      chapter_file_paths,
                      run_timestamp,
                      run_scope,
                      manifests_dir,
                      corpus_id=preflight_result.corpus_id,
                      chapter_sha256=preflight_result.chapter_sha256)

    # A.8: Initialize
    #   initialize DTO list for all questions generated in this run
    all_draft_questions: List[DraftQuestion] = [] #type: ignore
    total_questions = 0
    total_generated = 0     # records returned by the LLM, across batches
    total_rejected = 0   # records quarantined, across batches
    # all_quarantined gathers entries across batches: one per failure *event*, not per record.
    all_quarantined = []
    #  question type → chapter names never attempted, for strategies the breaker stopped
    strategy_stops = {}

    ## B. GENERATION STRATEGY LOOP (STRATEGY LEVEL):
    #  B.1: Loop through the selected question types from active strategy:
    for config in active_strategy:
        # create batch identifiers
        task_name = config.get('task_name', 'UnknownTask')
        # safety: ensure the name is URL/ID friendly (no spaces or weird chars)
        safe_task_name = task_name.replace(" ", "_").strip()
        batch_id = f"batch_{safe_task_name}_{short_uuid()}"
        logger.info("\n--- Starting Strategy: %s ---", task_name)
        question_type = config['file_prefix']

        # input token count for prompt template without formatting
        # Setup step: if this raises, the pass stops before any API generation calls (fail fast)
        template_token_count = measure_template_tokens(client,
                                                       config['model_name'],
                                                       config['prompt_file'])

        # CIRCUIT BREAKER: abort this strategy (q type) if too many calls fail in a row
        # Scope: counter is per-strategy (resets between question types) and resets
        # on any successful call.
        # > Initialize count for consecutive failures
        consecutive_failures = 0

        ## C. CHAPTER LOOP (CALL LEVEL)
        #     call = one API call over a chapter-chunk.
        #     Loop through batch_size number of chapters per loop (default = DEFAULT_BATCH_SIZE)
        batches = list(chunk_list(chapter_file_paths, batch_size))
        for i, chapter_batch in enumerate(batches):

            # Lineage (ADR-P2-027): certified sha256 of each chapter in this call's batch.
            # [] lookup on purpose: preflight hashed the same chapter_file_paths, so a
            # missing name is a bug and should fail loudly.
            source_chapter_sha256 = {
                p.name: preflight_result.chapter_sha256[p.name] for p in chapter_batch
            }

            # C.0: pacing (safe time delay for RPM limits) - sleep before each call except the first
            # TODO (pacing): only paces WITHIN a strategy — `i` resets per question type,
            # so the first call of each strategy fires straight after the previous
            # strategy's last call (with measure_template_tokens in that gap too).
            # Limits are per-key across all calls: loop position ≠ time since last call.
            # Proper fix: elapsed-time pacing at every call site. Low priority at 10 RPM.
            if i>0:
                delay = config.get('rate_limit_delay', 10)
                time.sleep(delay)

            # C.1: Safety check: abort run if consecutive failures reaches limit
            # Counts as a failure (cost spent, nothing saved) if:
            #   (i) the API call raises, or (ii) unusable, unparsable, or empty response
            # Note: Malformed-but-present answers are validation pipeline scope not this breaker's
            if consecutive_failures >= MAX_FAILURES:
                logger.error("🚨 Stopping %s due to %s consecutive failures.",
                             task_name, MAX_FAILURES)
                # gather list of chapters that were not attempted because of stop for reporting
                strategy_stops[question_type] = [p.name for batch in batches[i:] for p in batch]
                break

            # C.2: Initialize at call level
            call_id = f"call_{short_uuid()}"
            # Extract names for metadata (since chapter_batch is a list of Paths)
            first_chap = chapter_batch[0].stem  # chapter ref in output filename and logging
            source_files=[p.name for p in chapter_batch]
            output_file = build_run_artifact_path(output_dir, run_id, LLM_PASS_GEN, QUESTIONS)
            # Call entry = record of one API call; fields common to happy + failure branches
            call_entry_ctx = {
                'call_id' : call_id,
                'question_type' : question_type,
                'model' : config["model_name"],
                'prompt_version' : config["prompt_id"],
                'batch_id':  batch_id,
                'chapter_count' : len(chapter_batch),
                'source_files': source_files,
                'records_written' : 0,
            }
            # quarantine common entries
            quarantine_entry_ctx = {
                'run_id' : run_id,
                'call_id': call_id,
                'question_type' : question_type,
                'llm_pass' : llm_pass,
                'record_ids' : None, # call level failures happen before DTO construction = no id.
            }

            # C.3: prepare prompt (fill in template)
            final_prompt = prepare_prompt(chapter_batch,config['prompt_file'])

            # C.4: generate the full meta_data dict for call
            full_metadata = create_strategy_batch_metadata(run_id, batch_id,
                                                            call_id, run_timestamp,
                                                            config, source_files,
                                                            preflight_result.corpus_id,
                                                            source_chapter_sha256)
            try:
                # C.5: Make the API call
                response = make_api_call(client, final_prompt, config)

            # Transport failure branch
            except Exception as e:  # pylint: disable=broad-exception-caught
                failure_mode = FailureMode.TRANSPORT
                # create quarantine record
                entry = build_quarantine_entry(
                    **quarantine_entry_ctx,
                    error = e,
                    failure_mode= failure_mode,
                    raw_record = None,
                    )
                all_quarantined.append(entry)
                write_quarantine([entry], run_id, llm_pass, runs_dir)
                # API call status
                call_entry = GenerationCallEntry(
                                **call_entry_ctx,
                                tokens = {},  # no response ∴ no usage data
                                failure_mode = failure_mode,
                            )
                append_jsonl(call_entry, calls_file)
                logger.error(
                    "[call id: %s] (%s) API call failed for chapter %s — %s",
                    call_id, question_type, first_chap, e)
                consecutive_failures += 1
                continue

            # Confirm response is usable
            usable, finish_reason, prompt_feedback = check_response_usable(response)
            # update forensics
            full_metadata["finish_reason"] = finish_reason
            full_metadata["prompt_feedback"] = prompt_feedback
            # accounting (token counts from helper)
            token_breakdown = calculate_token_metrics(response, template_token_count)

            # Unusable response failure branch (empty or blocked)
            if not usable:
                failure_mode = FailureMode.NO_CANDIDATES
                # quarantine entry
                entry = build_quarantine_entry(
                                    **quarantine_entry_ctx,
                                    error = prompt_feedback or "no prompt feedback provided",
                                    failure_mode= failure_mode,
                                    raw_record = None,
                                    finish_reason = finish_reason,
                                    )
                all_quarantined.append(entry)
                write_quarantine([entry], run_id, llm_pass, runs_dir)
                # API call status
                call_entry = GenerationCallEntry(
                                **call_entry_ctx,
                                tokens = token_breakdown,
                                failure_mode = failure_mode,
                            )
                logger.warning(
                    "[call id: %s] (%s) no usable content — feedback=%s finish_reason=%s",
                     call_id, question_type, prompt_feedback, finish_reason,
                     )
                append_jsonl(call_entry, calls_file)
                consecutive_failures += 1
                continue

            # Unparsable response failure branch (cannot be converted valid jsonl)
            # check_response_usable guarantees text is present (usable requires it)
            response_text = response.text
            assert response_text is not None
            try:
                parsed_response = extract_json_from_response(response_text, logger)

            except (json.JSONDecodeError, ValueError) as e:
                failure_mode = FailureMode.UNPARSEABLE
                entry = build_quarantine_entry(
                    **quarantine_entry_ctx,
                    error = e,  # dont convert to str
                    failure_mode= failure_mode,
                    raw_record = response_text,
                    finish_reason = finish_reason,
                    )
                all_quarantined.append(entry)
                write_quarantine([entry], run_id, llm_pass, runs_dir)
                # API call status
                call_entry = GenerationCallEntry(
                                **call_entry_ctx,
                                tokens = token_breakdown,
                                failure_mode = failure_mode,
                                )
                reason = "not valid JSON" if isinstance(e,json.JSONDecodeError) else "wrong shape"
                logger.warning("[call id: %s] (%s) response unparseable (%s) — %s",
                                           call_id, question_type, reason, e)
                append_jsonl(call_entry, calls_file)
                consecutive_failures += 1
                continue

            # Undo the prompt-copy quote conversion (see curl_double_quotes):
            # past the parse, JSON no longer needs it and records should match the corpus
            parsed_response = [straighten_record_quotes(r) for r in parsed_response]

            # Empty response failure branch: valid json but empty (no records)
            if len(parsed_response) == 0 :
                failure_mode = FailureMode.EMPTY_RESULT
                entry = build_quarantine_entry(
                                    **quarantine_entry_ctx,
                                    error = "json contains zero records",
                                    failure_mode= failure_mode,
                                    raw_record = response_text,
                                    finish_reason = finish_reason,
                                    )
                all_quarantined.append(entry)
                write_quarantine([entry], run_id, llm_pass, runs_dir)
                # API call status
                call_entry = GenerationCallEntry(
                                **call_entry_ctx,
                                tokens = token_breakdown,
                                failure_mode = failure_mode,
                                records_generated = 0,
                                )
                logger.warning("[call id: %s] (%s) response was a valid JSON with zero records",
                                            call_id, question_type)
                append_jsonl(call_entry, calls_file)
                consecutive_failures += 1
                continue

            # C.6: save the parsed questions
            draft_questions, batch_quarantined, generated = process_and_save_response(
                run_id, batch_id, call_id,
                llm_pass,
                parsed_response,
                output_file,
                full_metadata,
                finish_reason,
                logger
                )
            # update with question count for the call
            written, rejected = len(draft_questions), len(batch_quarantined)

            # invariant: identity check
            # check for an unexpected exception or skip in process_and_save_response.
            if generated != written + rejected:
                logger.error(
                "[call id: %s] (%s) record accounting broken, generated %d != written %d + rejected %d "
                "(%d unaccounted). A record left the loop without being written or quarantined; "
                "check for an unexpected exception or skip in process_and_save_response.",
                call_id, question_type, generated, written, rejected,
                generated - (written + rejected),
                )

            # happy path call entry
            call_entry = GenerationCallEntry(
                **call_entry_ctx,                    # records_written=0 comes from ctx
                tokens=token_breakdown,
                output_file=output_file.name,
                records_generated=generated,
                quarantined=dict(Counter(q.failure_mode.value for q in batch_quarantined)),
            )
            call_entry.records_written = written

            #   quarantine records for batch and update total metrics
            all_quarantined.extend(batch_quarantined)
            total_generated += generated
            total_rejected += len(batch_quarantined)
            #   write quarantined records to jsonl for later inspection
            write_quarantine(batch_quarantined, run_id, llm_pass, runs_dir)

            # C.7: Assess if call was a failure (no questions generated)
            # if successful update total question count else update failure counter
            # generated > 0 guaranteed by the empty-result guard
            rejection_rate = rejected / generated
            if  written > 0:
                consecutive_failures = 0
                total_questions += written
                call_entry.all_rejected = False
                if rejection_rate >= REJECTION_RATE_THRESHOLD:
                    logger.warning(
                    "[call id: %s] (%s) high rejection rate %.0f%% (%d/%d records rejected, threshold %.0f%%). "
                    "Call succeeded but a high share of output failed DTO validation; check dto_construction "
                    "entries in the quarantine file for this call_id.",
                    call_id, question_type, rejection_rate * 100, rejected,
                    generated, REJECTION_RATE_THRESHOLD * 100,)
                logger.info("✅ [call id: %s] Saved %s questions. Total tokens: %s",
                                            call_id, written,
                                            call_entry.tokens['5_total_tokens'])

            else:
                # explicitly log the zero question failure event + the cost incurred
                # every parsed record failed DTO validation (rejected); tokens spent, nothing saved
                call_entry.all_rejected = True
                consecutive_failures += 1
                logger.warning("⚠️ [call id: %s] 0 questions saved. Tokens wasted: %s",
                                                                call_id,
                                                                call_entry.tokens['5_total_tokens'])
            # Step 4: write call entry to file (call.jsonl)
            append_jsonl(call_entry, calls_file)
            # collect draft questions from the call into run-level list
            all_draft_questions.extend(draft_questions)

    ## D: WRAP-UP
    # D.1: pass outcome for the receipt. Order matters: a pass can have a stopped
    # strategy AND no questions saved; that is FAILED, so check it first
    if total_questions == 0:
        status = PassStatus.FAILED
    elif strategy_stops:
        status = PassStatus.PARTIAL
    else:
        status = PassStatus.SUCCESS

    # D.2: summary report for Prefect UI / terminal
    # save actual metrics of run for traceability (run "reciept")
    receipt_path = save_run_completion(pipeline_id=pipeline_id,
                                       run_id=run_id,
                                       llm_pass=LLM_PASS_GEN,
                                       status=status,
                                       calls_file=calls_file,
                                       runs_dir=runs_dir,
                                       strategy_stopped_chapters=strategy_stops)
    # created from file (saved content)
    create_run_report(receipt_path, output_dir)

    # cross check: in-memory values vs. saved for discrepency
    actuals = json.loads(receipt_path.read_text())["actuals"]
    if (actuals["records_generated"], actuals["records_rejected"]) != (total_generated,
                                                                       total_rejected):
        logger.error("Receipt disagrees with runtime totals: saved generated=%s rejected=%s, "
                     "runtime generated=%d rejected=%d",
                     actuals["records_generated"], actuals["records_rejected"],
                     total_generated, total_rejected)

    # completion update
    logger.info("🏁 Generation Completed: %s",run_id)

    # for the caller (orchestrator): next pass's input + outcome.
    return PassResult(llm_pass=llm_pass,
                      status=status,
                      questions=all_draft_questions,
                      receipt_path=receipt_path)

if __name__ == "__main__":

    # test command:
    # python -m scripts.pipelines.generate_questions.generate_questions
    # --books BOOK_3 --tasks FR_Generation --limit 1 --trial

    # 1. Setup the Argument Parser
    parser = argparse.ArgumentParser(description="Run the Harry Potter Generation Pass.")

    # 2. Add parser arguments
    # 2.1. Common generation arguments (task, book, chapter, batch size)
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

    try:
        logs_dir = nb_cfg.TRIAL_LOGS_DIR if args.trial else LOGS_DIR
        # --trial redirects every output to the disposable tree; inputs are unaffected
        # Empty when not a trial, so the flow's own defaults apply.
        trial_dirs = {}
        if args.trial:
            trial_dirs = {
                "runs_dir": nb_cfg.TRIAL_RUNS_DIR,
                "output_dir": nb_cfg.TRIAL_GENERATED_QUESTIONS_DIR,
                "manifests_dir": nb_cfg.TRIAL_MANIFESTS_DIR,
            }
            for d in [*trial_dirs.values(), logs_dir]:
                d.mkdir(parents=True, exist_ok=True)

        # 4. Start the Run
        run_id, _ = start_run(
            is_trial=args.trial,
            logs_dir=logs_dir,
            )
        # 5. Run the Flow
        generation_pass(
            run_id=run_id,
            target_books=target_book_enums,
            target_chapters=args.chapters,
            tasks_to_run=args.tasks,
            chapter_limit=args.limit,
            batch_size=args.batch_size,
            **trial_dirs)
    except KeyboardInterrupt:
        # This catches Ctrl+C
        print("\n🛑 User aborted execution via KeyboardInterrupt.")
        # TODO Consider: can call a cleanup function e.g., save_partial_results()
        logger = logging.getLogger("prefect")
        logger.error("\n🛑 Pipeline execution aborted by user (KeyboardInterrupt).")
        sys.exit(130) # Standard exit code for Script Terminated by Ctrl-C
    except Exception as e:  # pylint: disable=broad-exception-caught
        # This catches crashes
        logger = logging.getLogger("prefect")
        logger.error("\n💥 Pipeline crashed with critical error: %s", e)
        sys.exit(1)
