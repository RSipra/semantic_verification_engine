"""
Telemetry - models and helpers

Currently models for LLM call records. Other accounting (evaluator tier routing,
local inference timing) would live here too if it needs the same treatment.

One accounting line per API call: identity, model, cost, and what the call
produced. The base carries what is true of every call; each pipeline's subclass
adds only its own fields, so a record documents its own shape.

Shared by the offline generation and enrichment passes. The validation pipeline
and the runtime judge will extend the same base once their LLM calls are
consolidated into a common service.

"""
from enum import Enum
from pydantic import BaseModel, model_validator, ConfigDict, Field
from core.constants import QuestionType

# Enum for the offline generation + enrichment pipeline failure modes
class FailureMode(str, Enum):
    """
    Enum definition for quarantine / failure modes used in
    offline question generation (and enrichment) pipeline.
    """
    TRANSPORT = "transport_failure"  # api call failed (transient or fail fast)
    NO_CANDIDATES = "no_candidates"  # api call returned no / unusable candidates
    UNPARSEABLE = "response_unparseable"  # api call returned a response that could not be parsed
    DTO_CONSTRUCTION = "dto_construction"  # api response couldn't be converted to LLM Pass DTO
    ID_MISMATCH = "id_mismatch" # response did not match existing id of question
    EMPTY_RESULT = "empty_result" # valid jsonl (passes parsable check) but empty list / zero records returned
    TRUNCATED_QUOTE = "truncated_quote"  # source_quote ends mid-clause (, or :): schema truncation signature
    OVERSIZED_QUOTE = "oversized_quote"  # source_quote longer than MAX_SOURCE_QUOTE_CHARS (runaway quote)

# Enum for pipeline payload LLM PassResult status
class PassStatus(str, Enum):
    """
    Outcome of one LLM pass: did it do what it planned? Written to the run receipt.
    Generation and enrichment judge it differently: see save_run_completion (status).
    """
    SUCCESS = "SUCCESS"
    PARTIAL = "PARTIAL"
    FAILED = "FAILED"

## LLM API CALLS

# common to all llm calls
class CallEntry(BaseModel):
    """
    One accounting line for a single LLM API call.

    Written to the run's calls jsonl as each call completes, and read back by
    save_run_completion to derive the run totals. Records that cost tokens but
    produced nothing are still entries — a call that failed is accounted for,
    not omitted.

    Dump with model_dump(mode="json") so the enum serialisesto its value. All
    fields are written, including optional ones set to None — a missing key then
    means the entry's shape lacks that field, not that it was unset.
    """
    # validator re-runs if a value is reassigned; unknown fields raise
    model_config = ConfigDict(validate_assignment=True, extra='forbid')

    call_id: str
    question_type: QuestionType
    model: str
    prompt_version: str
    tokens: dict
    # location where output jsonl saved (only for valid, empty for quarantined call)
    output_file: str | None = None
    # the number of llm records saved in jsonl checkpoint files
    records_written: int = 0
    # if llm call fails, add failure mode to call entry
    failure_mode: str | None = None
    # flag if all records were rejected (didnt pass dto construction)
    all_rejected: bool| None = None
    # summary dict of all quarantined entries within a call by failure mode
    quarantined: dict | None = None

    # make sure the output file name is recorded for valid records
    @model_validator(mode ='after')
    def output_file_matches_records(self):
        """Records that were written must name the file they went to"""
        if self.records_written > 0 and not self.output_file:
            raise ValueError("records were written but no output_file was recorded")
        return self

    @model_validator(mode="after")
    def failed_calls_produced_nothing(self):
        """A call that failed before evaluation cannot have written records"""
        if self.failure_mode and self.records_written:
            raise ValueError("a failed call cannot have written records")
        return self

## Question generation pipeline (Prefect)

# question generation llm pass
class GenerationCallEntry(CallEntry):
    """
    A generation call: one batch (default 2 full chapters at a time) for one question
    type in a single api call.

    Source files are whole chapters by default, or thematic excerpts for a
    thematic run. source_files is how many went into this call.

    No records_sent: the model decides how many questions a batch yields, so
    there is no expected count to compare against.
    """
    batch_id: str
    # from the batch plan, not len(source_files) — a thematic
    # run can cover fewer chapters than it has excerpt file
    chapter_count: int
    source_files: list[str]
    records_generated: int | None = None   # records parsed from response, before DTO construction

class EnrichmentCallEntry(CallEntry):
    """
    One API call in an enrichment pass.

    Adding how many records went into the call,
    and which slice of the pass's partition they came from.

    - `records_sent` is the denominator for this call's loss accounting —
       records_sent = records_written + records_rejected + batch_loss, each measured
       at a different point (send / DTO construction / disk write).
    - `chunk_index` is the position of this call's input within its question type's
       grouping, and is the join key back to the manifest. Generation has no
       equivalent: its input is a set of source documents, not an ordered partition,
       so it records which files it covered instead.
    - `quarantined` — <what it holds>
    """
    records_sent: int
    # position of this call's input slice within its pass's partition
    # (e.g. MCQ questions split into N question batches for enrichment)
    chunk_index: int

class QuarantineEntry(BaseModel):
    """Entry for tracking quarantined records."""
    run_id: str  # pipeline run id
    # provides batch id for llm pass
    question_type: QuestionType
    call_id: str
    llm_pass: str
    error: str
    failure_mode: FailureMode
    # evidence: the failing record as a dict (dto_construction), or the whole
    # response as text (response_unparseable); # None when no response exists.
    raw_record : str | dict | None = None
    finish_reason: str | None = None  # None if call failed
    # affected records; None for generation call-level failures (no records exist yet)
    record_ids: list[str] | None = None
    # None: no response; False: stored in full. True only in entries written before
    # Dec 2026, when long responses kept their first and last 1,000 characters.
    raw_record_truncated: bool | None = None


## RUN RECEIPT

class StrategyStop(BaseModel):
    """
    One question type stopped early by the generation circuit breaker.

    The breaker stops a question type (strategy) after `max_failures` consecutive
    calls that saved nothing; the pass then carries on with the next type. Calls
    that were never made leave no call entries, so this record is the only place
    the gap appears.

    Built by `_strategy_stop_row` (generation pipeline) when writing the run receipt:
    the flow supplies the chapters it never attempted; the streak is derived from
    the type's last `max_failures` call entries. Stored in the receipt's
    `strategy_stops`, keyed by question type, and read by the run report (and later
    a targeted re-run).
    """
    model_config = ConfigDict(extra='forbid')

    chapters_not_attempted: list[str] = Field(
        min_length=1,
        description="Chapter file names this question type never sent. At least one: "
                    "the breaker checks before a batch is sent, so that batch is unsent.")
    failure_streak: dict[str, int] = Field(
        min_length=1,
        description="Cause -> number of calls in the streak. Keys are FailureMode values "
                    "or 'all_rejected' (a call that succeeded but kept no records, which "
                    "is not a failure mode), hence str rather than FailureMode.")
    max_failures: int = Field(
        ge=1,
        description="The circuit-breaker limit in force for this run, recorded so the "
                    "receipt stays readable if the limit changes later.")

    @model_validator(mode ='after')
    def check_failure_streak_len(self):
        """
        The streak is exactly the calls that tripped the breaker, so its counts must
        add up to the limit. A mismatch means the streak was built from the wrong calls.
        """
        total = sum(self.failure_streak.values())  # pylint: disable=no-member
        if total != self.max_failures:
            raise ValueError(
                f"failure streak counts sum to {total}, expected max_failures={self.max_failures}")
        return self
