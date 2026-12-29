"""
Response schemas for the generation pass: the fields the LLM writes.

Sent as `response_schema` (with JSON mode) when a generation strategy sets
`json_response_schema` in pipeline_config.py, so the model's output is constrained to
valid JSON with every field present. Keep the field names in step with each prompt's output
format. DraftQuestion adds the pipeline metadata (ids, lineage, timestamps) and enforces
the content rules; a test checks every field here exists on DraftQuestion.

The fields are arranged in order the model should write them (the SDK sends it as
propertyOrdering). The schema lists reference first, then answer and question so that
the model picks the trivia kernel (evidence) first and uses it as its source.

Deliberately plain: required `str` fields, no Optionals, defaults or validators.
Sending the full DTO as a schema failed before (see run review 2026-12-11, findings 1, 2 and 5).
"""

from pydantic import BaseModel


class GenStdResponse(BaseModel):
    """One EX or FR question, as the model writes it."""

    question_type: str
    llm_predicted_category: str
    llm_predicted_difficulty: str
    # Quote > question and answer. The prompts' output format still lists the old
    # order; the schema decides at decoding.
    # TODO: align the output format and examples in the next prompt versions.
    source_reference: str
    source_quote: str
    answer: str
    question: str

class GenMcqResponse(GenStdResponse):
    """One MCQ question: the standard fields plus the four answer options."""

    mcq_options: list[str]
