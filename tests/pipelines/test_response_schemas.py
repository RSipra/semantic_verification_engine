"""
Response schemas for the generation pass (prompts/response_schemas.py).

The schemas describe what the model writes; DraftQuestion is what the pipeline builds from
it. These tests keep the two in step and check the wiring:

| Area      | Checks                                                                     |
|-----------|----------------------------------------------------------------------------|
| Drift     | every schema field exists on DraftQuestion; MCQ adds only mcq_options      |
| Config    | generation strategies send the right schema per type; enrichment sends none|
| API call  | make_api_call passes the strategy's schema, or None (plain JSON mode) , and|
|           | its thinking level, or none (model default)                                |
| Prompts   | the examples are valid JSON; prompt_id matches the prompt file's name      |
"""

import logging
from types import SimpleNamespace as NS
from typing import cast
import re

import pytest
from google import genai
from google.genai import types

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


# --- make_api_call passes the thinking level through ----------------------------------
@pytest.mark.parametrize("strategy_config, expected", [
    ({"model_name": "m", "thinking_level": "high"}, types.ThinkingLevel.HIGH),
    ({"model_name": "m"}, None),        # no key: the model's default level (Flash-Lite: minimal)
], ids=["thinking-level", "no-thinking-level"])
def test_make_api_call_passes_thinking_level_or_leaves_default(strategy_config, expected, monkeypatch):
    monkeypatch.setattr(gen, "get_run_logger", lambda: logging.getLogger("test"))
    client = _CapturingClient()
    gen.make_api_call.fn(cast(genai.Client, client), "prompt", strategy_config)
    [sent] = client.configs
    if expected is None:
        assert sent.thinking_config is None
    else:
        assert sent.thinking_config.thinking_level == expected

# --- prompts: the examples the model copies are valid JSON ----------------------------
@pytest.mark.parametrize("strategy", GENERATION_STRATEGY, ids=lambda s: s["task_name"])
def test_active_prompt_examples_are_valid_json(strategy):
    prompt_file = strategy["prompt_file"]
    assert check_text(prompt_file.read_text(encoding="utf-8")) is None


# --- prompts: prompt_id names the file that is loaded -----------------------------------
# Two version markers exist: prompt_id (stamped on every record) and the prompt file's
# name (what is loaded). Until one is derived from the other, they must agree, or records
# are stamped with a version that didn't run.
PROMPT_ID = re.compile(r"(?P<type>[A-Z]+)_v(?P<version>\d+(?:\.\d+)*)")
PROMPT_FILE = re.compile(r"(?P<type>[a-z]+)_master_prompt_v(?P<version>\d+(?:\.\d+)*)\.txt")


def prompt_version_mismatch(prompt_id: str, file_name: str) -> str | None:
    """None if prompt_id and the file name give the same type and version, else why not."""
    pid, pfile = PROMPT_ID.fullmatch(prompt_id), PROMPT_FILE.fullmatch(file_name)
    if pid is None or pfile is None:
        return f"can't read a version from {prompt_id!r} or {file_name!r}"
    if (pid["type"].lower(), pid["version"]) != (pfile["type"], pfile["version"]):
        return f"prompt_id {prompt_id!r} does not match prompt file {file_name!r}"
    return None


@pytest.mark.parametrize("strategy", GENERATION_STRATEGY, ids=lambda s: s["task_name"])
def test_prompt_id_matches_prompt_file(strategy):
    assert prompt_version_mismatch(strategy["prompt_id"], strategy["prompt_file"].name) is None


@pytest.mark.parametrize("prompt_id, file_name, agrees", [
    ("FR_v0.5", "fr_master_prompt_v0.5.txt", True),
    ("MCQ_v1.10", "mcq_master_prompt_v1.10.txt", True),    # multi-digit parts
    ("FR_v0.4", "fr_master_prompt_v0.5.txt", False),       # file bumped, id not
    ("FR_v0.5", "fr_master_prompt_v0.4.txt", False),       # id bumped, file not
    ("MCQ_v1.3", "fr_master_prompt_v1.3.txt", False),      # another type's file
    ("FR_v0.5", "fr_master_prompt_v0.50.txt", False),      # no prefix matches
    ("FR_v0.5", "fr_prompt.txt", False),                   # no version in the name
])
def test_version_check_on_invented_pairs(prompt_id, file_name, agrees):
    assert (prompt_version_mismatch(prompt_id, file_name) is None) is agrees
