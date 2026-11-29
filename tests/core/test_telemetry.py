"""
Tests for src/core/telemetry.py: the call-entry models' consistency rules.

A call entry is the accounting record of one API call (one line in the calls log). Its
validators reject entries that contradict themselves, so the receipt built from them can
trust the counts.

Replaces the EnrichmentCallEntry checks in scratchpad.py (1-4).
"""
# pylint: disable=missing-function-docstring   # test names describe the check
import pytest
from pydantic import ValidationError

from core.constants import QuestionType
from core.telemetry import EnrichmentCallEntry, FailureMode

CTX = {
    "call_id": "MCQ_batch0",
    "chunk_index": 0,
    "question_type": QuestionType.MCQ,
    "model": "test-model",
    "prompt_version": "v1",
    "records_sent": 20,
}


def test_failed_call_that_wrote_nothing_is_valid():
    entry = EnrichmentCallEntry(**CTX, tokens={}, failure_mode=FailureMode.TRANSPORT)
    assert entry.records_written == 0


def test_successful_call_is_valid():
    entry = EnrichmentCallEntry(**CTX, tokens={"5_total_tokens": 500},
                                records_written=20, output_file="x.jsonl")
    assert entry.failure_mode is None


def test_records_written_without_output_file_rejected():
    # records were written somewhere, but the entry doesn't say where
    with pytest.raises(ValidationError):
        EnrichmentCallEntry(**CTX, tokens={}, records_written=5)


def test_failed_call_that_wrote_records_rejected():
    # a call with a failure mode produced nothing, by definition
    with pytest.raises(ValidationError):
        EnrichmentCallEntry(**CTX, tokens={}, failure_mode=FailureMode.TRANSPORT,
                            records_written=5)


def test_entry_serialises_enums_to_values():
    dumped = EnrichmentCallEntry(**CTX, tokens={},
                                 failure_mode=FailureMode.TRANSPORT).model_dump(mode="json")
    assert dumped["failure_mode"] == FailureMode.TRANSPORT.value
    assert dumped["question_type"] == QuestionType.MCQ.value
    