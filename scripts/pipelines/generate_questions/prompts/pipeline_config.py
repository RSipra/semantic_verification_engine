'''
Configuration for offline pipelines (generation + enrichment)
------
Predefined models for each question type (model-per-type based on experimentation)

Single candidate per call (candidate_count removed): testing candidate_count > 1
for variety showed additional candidates were mostly repeats with marginal new
questions, at proportional extra output-token cost. Re-enable only with a
per-candidate failure-handling design.

TODO (sampling + thinking): current config was carried over from 2.5
experiments and has not been tested on gemini-3.1-flash-lite.
  - temperature=0.7, top_p=0.95: Google recommends leaving sampling params at
    defaults for all Gemini 3.x models (temp < 1.0 may cause looping /
    degraded output). Test removing them; use system-instruction rules if
    determinism is needed.
  - thinking_level: not set. Flash-Lite defaults to `minimal`, unlike the
    rest of Gemini 3 (default `high`). Tracer thinking share (20–40%) was
    2.5 Flash and does not transfer.
Before the book run: one smoke run to record 6_thinking_actual at default,
then compare quarantine rate + validation yield with sampling params removed.
Ref: ai.google.dev/gemini-api/docs/gemini-3 (Temperature, Thinking level)

SDK: migrated to google-genai (2026-11) — ThinkingConfig now available via
GenerateContentConfig(thinking_config=...); thinking experiment pending.
'''

from core.constants import QuestionType
from core.models import LexDraftQuestion, BronzeStandard, BronzeMCQ, DraftQuestion
import notebook_support.notebook_config as nb_cfg
from scripts.pipelines.generate_questions.prompts.response_schemas import (GenStdResponse,
                                                                           GenMcqResponse)

# version of the generation strategy (for reproducibility and tracking)
GEN_STRATEGY_VERSION = "generation_strategy_v1.0"
MODEL = "gemini-3.1-flash-lite"

## General pipeline constants
# threshold to issue warning based on rejected (quarantined) : generation ratio
REJECTION_RATE_THRESHOLD = 0.7
# Generation Pipeline settings (circuit breaker limit - how many failed runs before aborting pipeline)
MAX_FAILURES = 5
# Chapters per API call: one, so each chapter gets its own quota by structure (ADR-P2-028; tests pin it)
DEFAULT_BATCH_SIZE = 1
# Longest source_quote kept; longer ones are quarantined as oversized_quote. About twice the
# normal maximum (435 to 486 characters in the E12 trials; one runaway quote reached 13,362).
MAX_SOURCE_QUOTE_CHARS = 1000

GENERATION_STRATEGY =[
    {
        "task_name": "EX_Generation",
        "model_name": MODEL,
        "prompt_id": "EX_v0.3",
        "prompt_file": nb_cfg.PROMPTS_DIR / "ex_master_prompt_v0.3.txt",
        "file_prefix": "EX",  # prefix to use in naming output files
        "json_response_schema": list[GenStdResponse],  # standardized schema
        "rate_limit_delay": 10,   # conservative spacing for the model's free-tier RPM limit
        "temperature": 0.7,
        "max_output_tokens": 12000,
        "top_p": 0.95,
    },
    {
        "task_name": "MCQ_Generation",
        "model_name": MODEL,
        "prompt_id": "MCQ_v1.4",
        "prompt_file": nb_cfg.PROMPTS_DIR / "mcq_master_prompt_v1.4.txt",
        "file_prefix": "MCQ",
        "json_response_schema": list[GenMcqResponse],  # standardized schema
        "rate_limit_delay": 10,  # conservative spacing for the model's free-tier RPM limit
        "temperature": 0.7,
        "max_output_tokens": 12000,
        "top_p": 0.95,
    },
    {
        "task_name": "FR_Generation",
        "model_name": MODEL,
        "prompt_id": "FR_v0.6",
        "prompt_file": nb_cfg.PROMPTS_DIR / "fr_master_prompt_v0.6.txt",
        "file_prefix": "FR",
        "json_response_schema": list[GenStdResponse],
        "rate_limit_delay":  10,  # conservative spacing for the model's free-tier RPM limit
        "temperature": 0.7,
        "max_output_tokens": 12000,
        "top_p": 0.95,
    }
]

ENRICHMENT_STRATEGY={
    "lex_enrichment":
    {
        "model_name": MODEL,
        "prompt_id": "lex_enrich_v0",
        "prompt_file": nb_cfg.PROMPTS_DIR / "lex_enrichment_prompt_master_v0.txt",
        "llm_pass": "lex_enrichment",
        "input_dto": DraftQuestion,
        "output_dto": {
            QuestionType.EX: LexDraftQuestion,
            QuestionType.MCQ: LexDraftQuestion,
            QuestionType.FR: LexDraftQuestion},  # standardized schema for all question types
        "enrichment_prompt_version_field_name": "lex_enrich_prompt_version",
        "enrichment_fields": {"hint_1", "hint_2", "hint_3", "explanation", "answer_variations"},
        "rate_limit_delay": 10,
        "temperature": 0.7,
        "max_output_tokens": 12000,
        "top_p": 0.95,
        # localized warning: ratio of quarantined records to records returned by the LLM for the batch.
        "max_batch_failure_rate": 0.10,
        # full-run warning: same ratio as a batch accumulated across all batches
        "max_run_failure_rate": 0.05,
    },
    "semantic_enrichment":
    {
        "model_name": MODEL,
        "prompt_id": "semantic_enrich_v0",
        "prompt_file": nb_cfg.PROMPTS_DIR / "semantic_enrichment_prompt_master_v0.txt",
        "llm_pass": "semantic_enrichment",
        "input_dto": LexDraftQuestion,
        "output_dto": {
            QuestionType.EX: BronzeStandard,
            QuestionType.MCQ: BronzeMCQ,
            QuestionType.FR: BronzeStandard
        },
        "enrichment_prompt_version_field_name": "semantic_enrich_prompt_version",
        "enrichment_fields": {"semantic_entity_refs","semantic_lore_concepts"},
        "rate_limit_delay": 10,
        "temperature": 0.7,
        "max_output_tokens": 12000,
        "top_p": 0.95,
        # localized warning: ratio of quarantined records to records returned by
        # the LLM for the batch.
        "max_batch_failure_rate": 0.10,
        # full-run warning: same ratio as a batch accumulated across all batches
        "max_run_failure_rate": 0.05,
    }
}
