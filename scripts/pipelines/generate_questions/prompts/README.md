# Prompt Library

This directory contains versioned prompt definitions used by the Content Factory pipelines.

Each prompt is treated as a first-class, versioned artifact. Prompt identifiers are recorded
in generated dataset rows to preserve provenance and support debugging and iteration.

## Prompt conventions

- Each prompt file defines a unique `prompt_id`
- Prompt files are versioned via Git
- Pipelines record `prompt_id` and `generation_run_id` per generated question
- After editing a prompt, run `python scripts/dev/check_prompt_examples.py` from the repo root: the ---EXAMPLES--- block must be valid JSON, because the model copies it

## Prompt versions

Receipts and manifests record `prompt_id`. The folder holds only the current file for each
type; older versions are in git history (`git log --follow <file>`, or `git show <commit>:<path>`
with the code commit from the run's review).

| prompt_id | In use | Change | Why |
|-|-|-|-|
| EX_v0.2 | current | — | — |
| FR_v0.4 | from 2026-12-15 | Fixed the examples: missing commas | Examples were invalid JSON; models copy them (run review 2026-12-11, finding 4) |
| FR_v0.3 | until 2026-12-15 (Book 3) | — | — |
| MCQ_v1.2 | from 2026-12-15 | Fixed the examples: `options` → `mcq_options`, a missing quote, missing and trailing commas; removed the duplicate difficulty line | as above |
| MCQ_v1.1 | until 2026-12-15 (Book 3) | — | — |
| lex_enrich_v0 | current | — | — |
| semantic_enrich_v0 | current | — | — |

## Active prompts

### EX questions
- `ex_questions_v1.yaml` – Initial explanatory question generation
- `ex_questions_v2.yaml` – Refined prompt with tighter answer constraints

### FR questions
- `fr_questions_v1.yaml` – Short factual recall questions

## Notes

Prompt experimentation and evaluation are performed in notebooks under
`scripts/research/`. Once stabilized, prompts are promoted here for use in pipelines.