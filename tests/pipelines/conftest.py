"""
Shared fixtures for the pipeline tests (generation and enrichment).

Fakes mirror the google-genai response shape closely enough for the pipeline helpers:
response.candidates[0].finish_reason.name / .content.parts, response.text,
response.prompt_feedback, response.usage_metadata.<field>_count. No API calls.
"""
import logging
from types import SimpleNamespace as NS

import pytest
from prefect.testing.utilities import prefect_test_harness

import scripts.pipelines.generate_questions.generate_questions as gen


# --- fake API responses -------------------------------------------------------------
def _usage(prompt=10, candidates=5, cached=0, thoughts=0, tool_use=0, total=None):
    """usage_metadata; total defaults to the SDK identity (prompt+candidates+thoughts+tool_use)."""
    if total is None:
        total = prompt + candidates + thoughts + tool_use
    return NS(prompt_token_count=prompt, candidates_token_count=candidates,
              cached_content_token_count=cached, thoughts_token_count=thoughts,
              tool_use_prompt_token_count=tool_use, total_token_count=total)


def _cand(finish, parts):
    """Candidate; finish=None -> finish_reason None, parts=None -> content None."""
    return NS(finish_reason=NS(name=finish) if finish else None,
              content=NS(parts=parts) if parts is not None else None)


def _resp(candidates, text, prompt_feedback=None, usage_metadata=None):
    """Response; always carries .text (the real SDK has it: None when there is no text)."""
    return NS(candidates=candidates, prompt_feedback=prompt_feedback, text=text,
              usage_metadata=usage_metadata if usage_metadata is not None else _usage())


def _text_response(text):
    """A usable response whose text is `text` (finish_reason STOP)."""
    return _resp([_cand("STOP", [NS(text=text)])], text)


@pytest.fixture
def fake():
    """Builders for fake API responses: fake.usage / fake.cand / fake.resp / fake.text_response."""
    return NS(usage=_usage, cand=_cand, resp=_resp, text_response=_text_response)


# --- logging ------------------------------------------------------------------------
@pytest.fixture
def plain_logger(monkeypatch):
    """
    Replace Prefect's get_run_logger in the generation module with a plain logger.

    Helpers such as calculate_token_metrics and write_quarantine call get_run_logger(),
    which only works inside a Prefect flow or task run. Unit tests call the helpers
    directly, so they get a standard logger instead (caplog can still capture it).
    """
    logger = logging.getLogger("pipeline-tests")
    monkeypatch.setattr(gen, "get_run_logger", lambda: logger)
    return logger

# --- Prefect ------------------------------------------------------------------------
@pytest.fixture(scope="session")
def prefect_backend():
    """
    One temporary Prefect backend for the whole test session (flow tests only).

    Running a flow needs a Prefect API. Without this, each flow run starts its own
    temporary server (slow, and it timed out in the scratchpads). Session scope: started
    once, shared by every flow test, shut down at the end.
    """
    with prefect_test_harness():
        yield
