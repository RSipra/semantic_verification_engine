"""
Tests for src/core/models.py: the producer chain up to the Bronze gate.

DraftQuestion (generation pass) -> LexDraftQuestion (lexical enrichment) -> the Bronze
classes (semantic enrichment; the structural gate into Bronze). Validators carry the
rules that differ by source (legacy vs synthetic) and by format (Standard vs MCQ).

Written before the models refactor (one Bronze class per format, a registry without
the source level) as a safety net: the rules here must hold before and after it. Two
helpers isolate what the refactor changes (the Bronze class names and the registry
shape): `bronze_class` and `registry_entries`.

The strict xfail tests state rules that are planned but not built yet: synthetic
records need a category and a difficulty, and no field may be an empty string. They
are reported as "expected failure" today; once a rule is built they start passing,
strict=True turns that into a failure, and the marker must be removed. So a planned
rule can't be built (or forgotten) without the test noticing.

All text is invented: no corpus text in tests.
"""
# pylint: disable=missing-function-docstring   # test names describe the check
import numpy as np
import pytest
from pydantic import ValidationError

from core.constants import QuestionSource, QuestionType
from core.models import (
    VALIDATION_REGISTRY,
    DataTier,
    DraftQuestion,
    LexDraftQuestion,
    MCQuestion,
)

# ---------------------------------------------------------------------------------------
# Invented records
# ---------------------------------------------------------------------------------------
META = {
    "generation_model": "test-model",
    "timestamp": "2026-12-17T00:00:00+00:00",
    "generation_pipeline_id": "pipe_test",
    "generation_strategy_version": "strategy_test",
}

LEX = {
    "lex_enrich_prompt_version": "lex_test",
    "answer_variations": ["blue"],
    "hint_1": "Invented hint one.",
    "hint_2": "Invented hint two.",
    "hint_3": "Invented hint three.",
    "explanation": "Invented explanation.",
}

SEMANTIC = {
    "semantic_enrich_prompt_version": "semantic_test",
    "semantic_entity_refs": ["invented door"],
    "semantic_lore_concepts": ["invented colour"],
}

MCQ_FIELDS = {
    "question_type": "MCQ",
    "answer": "Blue",
    "mcq_options": ["Blue", "Red", "Green", "Gold"],
}


def synthetic(**override) -> dict:
    record = {
        **META,
        "generation_prompt_version": "fr_prompt_test",
        "question_type": "FR",
        "question_source": "synthetic",
        "syn_id": "run_batch_call_0",
        "question": "What colour is invented test door 1?",
        "answer": "Blue",
        "llm_predicted_category": "Character Detail",
        "llm_predicted_difficulty": "Medium",
        "source_reference": "Book X Chapter 01",
        "source_quote": "Invented test door 1 was painted blue.",
    }
    record.update(override)
    return record


def legacy(**override) -> dict:
    record = {
        **META,
        "question_type": "FR",
        "question_source": "legacy",
        "original_question_id": 7,
        "question": "What colour is invented test door 2?",
        "answer": "Red",
    }
    record.update(override)
    return record


# ---------------------------------------------------------------------------------------
# What the refactor changes: update these two helpers, not the tests
# ---------------------------------------------------------------------------------------
def bronze_class(question_type: QuestionType, source: QuestionSource) -> type:
    """The Bronze-gate class for a format (and, before the refactor, a source)."""
    return VALIDATION_REGISTRY[DataTier.BRONZE][question_type]


def registry_entries() -> list[tuple[str, QuestionType, type]]:
    """(label, question type, class) for every validation-registry entry."""
    return [
        (tier.value, qtype, cls)
        for tier, scheme in VALIDATION_REGISTRY.items()
        for qtype, cls in scheme.items()
    ]


# ---------------------------------------------------------------------------------------
# DraftQuestion: source rules
# ---------------------------------------------------------------------------------------
def test_synthetic_draft_is_valid():
    draft = DraftQuestion(**synthetic())
    assert draft.question_source == "synthetic"
    assert draft.syn_id == "run_batch_call_0"


@pytest.mark.parametrize("field", ["syn_id", "source_reference", "source_quote"])
def test_synthetic_draft_requires_its_source_fields(field):
    with pytest.raises(ValidationError, match=field):
        DraftQuestion(**synthetic(**{field: None}))


def test_legacy_draft_is_valid_without_synthetic_fields():
    draft = DraftQuestion(**legacy())
    assert draft.syn_id is None
    assert draft.source_quote is None
    assert draft.generation_prompt_version == "legacy"   # placeholder added for legacy


def test_legacy_draft_requires_original_question_id():
    with pytest.raises(ValidationError, match="original_question_id"):
        DraftQuestion(**legacy(original_question_id=None))


def test_synthetic_draft_requires_a_prompt_version():
    record = synthetic()
    del record["generation_prompt_version"]
    with pytest.raises(ValidationError, match="generation_prompt_version"):
        DraftQuestion(**record)


# ---------------------------------------------------------------------------------------
# DraftQuestion: MCQ rules
# ---------------------------------------------------------------------------------------
def test_mcq_draft_is_valid():
    assert DraftQuestion(**synthetic(**MCQ_FIELDS)).mcq_options == MCQ_FIELDS["mcq_options"]


@pytest.mark.parametrize(
    "override",
    [
        {"mcq_options": None},
        {"mcq_options": ["Blue", "Red", "Green"]},
        {"mcq_options": ["Blue", "Red", "Green", "Gold", "Grey"]},
        {"answer": "Purple"},
    ],
    ids=["no_options", "three_options", "five_options", "answer_not_an_option"],
)
def test_mcq_draft_rules(override):
    with pytest.raises(ValidationError):
        DraftQuestion(**synthetic(**{**MCQ_FIELDS, **override}))


def test_non_mcq_draft_needs_no_options():
    assert DraftQuestion(**synthetic(question_type="EX")).mcq_options is None


# ---------------------------------------------------------------------------------------
# DraftQuestion: planned rules, not built yet
# ---------------------------------------------------------------------------------------
@pytest.mark.parametrize("field", ["llm_predicted_category", "llm_predicted_difficulty"])
def test_synthetic_draft_requires_category_and_difficulty(field):
    with pytest.raises(ValidationError):
        DraftQuestion(**synthetic(**{field: None}))


@pytest.mark.parametrize(
    "field",
    ["question", "answer", "source_reference", "source_quote",
     "llm_predicted_category", "llm_predicted_difficulty"],
)
@pytest.mark.parametrize("value", ["", "   "], ids=["empty", "whitespace"])
def test_synthetic_draft_rejects_empty_strings(field, value):
    with pytest.raises(ValidationError):
        DraftQuestion(**synthetic(**{field: value}))


def test_legacy_draft_still_allows_missing_synthetic_fields():
    """Guard for the planned rules: they must not apply to legacy records."""
    draft = DraftQuestion(**legacy())
    assert draft.llm_predicted_category is None
    assert draft.source_reference is None


# ---------------------------------------------------------------------------------------
# LexDraftQuestion: lexical enrichment rules
# ---------------------------------------------------------------------------------------
def test_lex_draft_is_valid():
    assert LexDraftQuestion(**synthetic(), **LEX).hint_1 == LEX["hint_1"]


@pytest.mark.parametrize("field", ["hint_1", "hint_2", "hint_3", "explanation"])
@pytest.mark.parametrize("value", ["", "   "], ids=["empty", "whitespace"])
def test_lex_draft_rejects_blank_hints_and_explanation(field, value):
    with pytest.raises(ValidationError):
        LexDraftQuestion(**synthetic(), **{**LEX, field: value})


@pytest.mark.parametrize(
    "override",
    [
        {"answer_variations": []},
        {"answer_variations": ["blue", "  "]},
        {"question_type": "EX", "answer_variations": ["a", "b", "c", "d"]},
    ],
    ids=["none", "blank_variation", "ex_more_than_three"],
)
def test_lex_draft_answer_variation_rules(override):
    record = {**synthetic(), **LEX, **override}
    with pytest.raises(ValidationError):
        LexDraftQuestion(**record)


def test_lex_draft_converts_numpy_arrays_to_lists():
    lex = LexDraftQuestion(**synthetic(), **{**LEX, "answer_variations": np.array(["blue"])})
    assert lex.answer_variations == ["blue"]

@pytest.mark.parametrize("cls_name", ["lex", "bronze"])
def test_blank_core_field_rejected_in_later_classes(cls_name):
    """The rule is inherited: a later validator with the same name would silently drop it."""
    record = {**synthetic(question="   "), **LEX}
    cls = LexDraftQuestion
    if cls_name == "bronze":
        record.update(SEMANTIC)
        cls = bronze_class(QuestionType.FR, QuestionSource.SYNTHETIC)
    with pytest.raises(ValidationError):
        cls(**record)

# ---------------------------------------------------------------------------------------
# Bronze gate: the class each format reaches after semantic enrichment
# ---------------------------------------------------------------------------------------
@pytest.mark.parametrize("qtype", [QuestionType.EX, QuestionType.FR])
def test_synthetic_standard_record_reaches_bronze(qtype):
    record = {**synthetic(question_type=qtype.value), **LEX, **SEMANTIC}
    cls = bronze_class(qtype, QuestionSource.SYNTHETIC)
    assert cls(**record).question_type == qtype.value


def test_synthetic_mcq_record_reaches_bronze():
    record = {**synthetic(**MCQ_FIELDS), **LEX, **SEMANTIC}
    cls = bronze_class(QuestionType.MCQ, QuestionSource.SYNTHETIC)
    assert cls(**record).mcq_options == MCQ_FIELDS["mcq_options"]


def test_legacy_record_reaches_bronze():
    """A legacy-shaped record passes the Bronze class for its format."""
    record = {**legacy(), **LEX, **SEMANTIC}
    cls = bronze_class(QuestionType.FR, QuestionSource.LEGACY)
    assert cls(**record).original_question_id == 7


def test_bronze_mcq_accepts_answer_with_surrounding_spaces():
    record = {**synthetic(**{**MCQ_FIELDS, "mcq_options": [" Blue ", "Red", "Green", "Gold"],
                             "answer": " Blue "}), **LEX, **SEMANTIC}
    assert bronze_class(QuestionType.MCQ, QuestionSource.SYNTHETIC)(**record)


def test_bronze_requires_semantic_fields():
    record = {**synthetic(), **LEX}   # semantic enrichment missing
    with pytest.raises(ValidationError):
        bronze_class(QuestionType.FR, QuestionSource.SYNTHETIC)(**record)


# ---------------------------------------------------------------------------------------
# Validation registry: shape
# ---------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "label, qtype, cls",
    registry_entries(),
    ids=[f"{label}/{qtype.value}" for label, qtype, _ in registry_entries()],
)
def test_registry_mcq_entries_carry_the_mcq_mixin(label, qtype, cls):
    assert issubclass(cls, MCQuestion) == (qtype == QuestionType.MCQ), label


@pytest.mark.parametrize("tier", [DataTier.BRONZE, DataTier.SILVER, DataTier.GOLD])
def test_registry_covers_every_generated_type_per_tier(tier):
        assert set(VALIDATION_REGISTRY[tier]) == {
            QuestionType.EX, QuestionType.FR, QuestionType.MCQ}
