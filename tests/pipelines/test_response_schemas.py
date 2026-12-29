"""
Response schemas for the generation pass (prompts/response_schemas.py).

The schemas describe what the model writes; DraftQuestion is what the pipeline builds from
it. These tests keep the two in step and check the wiring:

| Area      | Checks                                                                     |
|-----------|----------------------------------------------------------------------------|
| Drift     | every schema field exists on DraftQuestion; MCQ adds only mcq_options      |
| Config    | generation strategies send the right schema per type; enrichment sends none |
| API call  | make_api_call passes the strategy's schema, or None (plain JSON mode)      |
"""

import logging
from types import SimpleNamespace as NS
from typing import cast

import pytest
from google import genai

from core.models import DraftQuestion
import scripts.pipelines.generate_questions.generate_questions as gen
from scripts.pipelines.generate_questions.prompts.pipeline_config import (
    ENRICHMENT_STRATEGY, GENERATION_STRATEGY)
from scripts.pipelines.generate_questions.prompts.response_schemas import (GenMcqResponse,
                                                                           GenStdResponse)
from scripts.dev.check_prompt_examples import check_text

# --- drift: schema fields vs DraftQuestion --------------------------------------------
@pytest.mark.parametrize("schema", [GenStdResponse, GenMcqResponse])
def test_schema_fields_exist_on_draft_question(schema):
    missing = set(schema.model_fields) - set(DraftQuestion.model_fields)
    assert not missing, f"{schema.__name__} fields not on DraftQuestion: {missing}"


def test_mcq_schema_adds_only_mcq_options():
    assert set(GenMcqResponse.model_fields) - set(GenStdResponse.model_fields) == {"mcq_options"}


@pytest.mark.parametrize("schema", [GenStdResponse, GenMcqResponse])
def test_evidence_then_answer_then_question(schema):          # <- new
    # The model writes fields in schema order: quote first, then the answer drawn
    # from it, then the question that leads to that answer.
    fields = list(schema.model_fields)
    assert fields.index("source_quote") < fields.index("answer") < fields.index("question")


# --- config: which strategy sends which schema ----------------------------------------
EXPECTED = {"EX": GenStdResponse, "FR": GenStdResponse, "MCQ": GenMcqResponse}


@pytest.mark.parametrize("strategy", GENERATION_STRATEGY, ids=lambda s: s["task_name"])
def test_generation_strategy_sends_schema_for_its_type(strategy):
    expected = EXPECTED[strategy["file_prefix"]]
    assert strategy["json_response_schema"] == list[expected]


@pytest.mark.parametrize("name", list(ENRICHMENT_STRATEGY))
def test_enrichment_strategies_send_no_schema(name):
    assert "json_response_schema" not in ENRICHMENT_STRATEGY[name]


# --- make_api_call passes the schema through ------------------------------------------
class _CapturingClient:
    """Stands in for genai.Client: records the config of each generate_content call."""
    def __init__(self):
        self.configs = []
        self.models = NS(generate_content=self._generate_content)

    def _generate_content(self, model, contents, config):
        self.configs.append(config)
        return NS(text="[]")


@pytest.mark.parametrize("strategy_config, expected", [
    ({"model_name": "m", "json_response_schema": list[GenStdResponse]}, list[GenStdResponse]),
    ({"model_name": "m"}, None),        # no key: plain JSON mode (the enrichment case)
], ids=["schema", "no-schema"])
def test_make_api_call_passes_schema_or_none(strategy_config, expected, monkeypatch):
    # get_run_logger only works inside a running flow; a plain logger stands in
    monkeypatch.setattr(gen, "get_run_logger", lambda: logging.getLogger("test"))
    client = _CapturingClient()
    # a stand-in with only the method make_api_call uses; cast tells the type checker it's deliberate
    gen.make_api_call.fn(cast(genai.Client, client), "prompt", strategy_config)
    [sent] = client.configs
    assert sent.response_mime_type == "application/json"
    if expected is None:
        assert sent.response_schema is None
    else:
        assert sent.response_schema is not None    # the SDK may convert the class; presence is the contract

# --- prompts: the examples the model copies are valid JSON ----------------------------
@pytest.mark.parametrize("strategy", GENERATION_STRATEGY, ids=lambda s: s["task_name"])
def test_active_prompt_examples_are_valid_json(strategy):
    prompt_file = strategy["prompt_file"]
    assert check_text(prompt_file.read_text(encoding="utf-8")) is None
