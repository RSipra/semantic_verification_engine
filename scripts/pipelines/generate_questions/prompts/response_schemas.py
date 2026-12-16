"""
Response schemas for the generation pass: the fields the LLM writes.

Sent as `response_schema` (with JSON mode) when a generation strategy sets
`json_response_schema` in pipeline_config.py, so the model's output is constrained to
valid JSON with every field present. Keep these in step with each prompt's output
format. DraftQuestion adds the pipeline metadata (ids, lineage, timestamps) and enforces
the content rules; a test checks every field here exists on DraftQuestion.

Deliberately plain: required `str` fields, no Optionals, defaults or validators.
Sending the full DTO as a schema failed before (see run review 2026-12-11, findings 1, 2 and 5).
"""

from pydantic import BaseModel


class GenStdResponse(BaseModel):
    """One EX or FR question, as the model writes it."""

    question_type: str
    llm_predicted_category: str
    llm_predicted_difficulty: str
    question: str
    answer: str
    source_reference: str
    source_quote: str

class GenMcqResponse(GenStdResponse):
    """One MCQ question: the standard fields plus the four answer options."""

    mcq_options: list[str]
