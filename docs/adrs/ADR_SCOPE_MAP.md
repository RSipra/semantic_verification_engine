# ADR Scope Map

Which code each ADR governs. This file is the single source for ADR scope; ADR titles and statuses live in the ADRs themselves.

Paths change for code reasons (moves, renames, refactors), not decision reasons, so scope is kept here rather than inside the ADRs. A refactor updates this one file and leaves frozen ADRs untouched.

## How to use it

From the repo root:

| Command | Does |
|-|-|
| `python scripts/dev/adr_drift_scope.py` | ADRs touched by uncommitted changes |
| `python scripts/dev/adr_drift_scope.py <commit>` | ADRs touched by everything changed since `<commit>`, uncommitted changes included |
| `python scripts/dev/adr_drift_scope.py --check` | Checks this map only; exits 1 if a check fails |

Every run also checks the map against the ADR files and the code:

- every ADR file has a row here, and every row names an ADR file
- every path below matches at least one file in the repo (catches moves and renames)
- every ADR's heading ID matches its file name

## Layout rules (the script reads this file)

- Full repo-relative paths in backticks, comma-separated
- A trailing `/` for a folder; `*` for a glob
- `None (reason)` for an ADR with no code yet (not built, deferred, or a practice rather than code)
- A file takes the ADRs of every row it matches

---

## Scope

| ADR | Scope |
|-|-|
| P1-001 | `src/game_app/` |
| P1-002 | `src/core/enforce_schema.py`, `src/engine/startup.py`, `src/notebook_support/schemas.py` |
| P1-003 | `src/notebook_support/eda_scripts.py` |
| P1-004 | `dockerfile`, `deploy/` |
| P2-001 | `scripts/pipelines/generate_questions/enrich_questions.py`, `scripts/pipelines/generate_questions/prompts/pipeline_config.py`, `scripts/pipelines/generate_questions/prompts/*.txt` |
| P2-002 | `src/core/models.py`, `src/core/enforce_schema.py`, `data/*.dvc`, `notebooks/01_demos/01_tracer/02_medallion_data_validation.ipynb` |
| P2-003 | `notebooks/01_demos/01_tracer/03_context_feature_layer_foundation.ipynb` |
| P2-004 | `scripts/pipelines/generate_questions/prompts/pipeline_config.py`, `scripts/pipelines/generate_questions/generate_questions.py`, `src/engine/services/llm_service.py`, `requirements.txt` |
| P2-005 | `src/engine/evaluators/`, `src/engine/dto.py`, `src/engine/services/llm_service.py`, `src/core/embeddings.py`, `src/core/preprocessing.py` |
| P2-006 | None (FastAPI service not built) |
| P2-007 | `src/game_app/view.py` |
| P2-008 | `src/game_app/main.py`, `scripts/pipelines/generate_questions/generate_questions.py` |
| P2-009 | `data/*.dvc`, `.dvc/`, `requirements-dev.txt` |
| P2-010 | `scripts/pipelines/generate_questions/generate_questions.py`, `scripts/pipelines/generate_questions/enrich_questions.py`, `scripts/pipelines/generate_questions/run_question_pipeline.py`, `src/core/telemetry.py`, `tests/pipelines/`, `pyproject.toml` |
| P2-011 | `src/core/models.py`, `src/core/enforce_schema.py`, `notebooks/01_demos/01_tracer/02_medallion_data_validation.ipynb`, `requirements.txt` |
| P2-012 | `scripts/research/legacy_update/`, `notebooks/02_research/05_Legacy_dataset_update.ipynb` |
| P2-013 | `src/core/embeddings.py`, `src/core/download_models.py`, `src/core/settings.py`, `src/core/models.py`, `src/engine/startup.py`, `scripts/dev/embed_parity_check.py` |
| P2-014 | `src/notebook_support/eda_scripts.py`, `scripts/pipelines/generate_questions/prompts/*.txt` |
| P2-015 | None (statistical QC not built) |
| P2-016 | None (deferred) |
| P2-017 | `dockerfile`, `deploy/` |
| P2-018 | `src/game_app/game_controller.py`, `src/game_app/session_storage.py` |
| P2-019 | `src/core/constants.py`, `scripts/pipelines/generate_questions/prompts/*.txt` |
| P2-020 | `notebooks/02_research/07_qa_validation_workflow/`, `notebooks/01_demos/01_tracer/02_medallion_data_validation.ipynb` |
| P2-021 | `src/core/models.py` |
| P2-022 | None (GLiNER tagging not built) |
| P2-023 | `src/core/models.py`, `scripts/pipelines/generate_questions/generate_questions.py`, `scripts/pipelines/generate_questions/enrich_questions.py`, `scripts/pipelines/generate_questions/prompts/pipeline_config.py`, `src/notebook_support/schemas.py`, `scripts/pipelines/generate_questions/prompts/response_schemas.py` |
| P2-024 | `src/core/models.py`, `src/core/telemetry.py` |
| P2-025 | `src/notebook_support/tracer_*_v0.py`, `src/notebook_support/tracer_utils.py`, `notebooks/01_demos/01_tracer/` |
| P2-026 | `scripts/corpus/`, `data/06_books.dvc`, `tests/corpus/`, `scripts/pipelines/generate_questions/generate_questions.py` |
| P2-027 | `scripts/corpus/preflight.py`, `scripts/pipelines/generate_questions/generate_questions.py`, `src/core/models.py`, `tests/pipelines/test_generate_questions.py` |
| P2-028 | `scripts/pipelines/generate_questions/prompts/pipeline_config.py`, `scripts/pipelines/generate_questions/generate_questions.py`, `scripts/pipelines/generate_questions/run_question_pipeline.py`, `tests/pipelines/test_generate_questions.py`, `tests/pipelines/test_run_question_pipeline.py` |
| P3-001 | None (deferred) |
| P3-002 | None (deferred) |

---

## Paths with no ADR

Changed files here are not reported as missing from the map.

- `docs/`, `assets/`, `README.md`, `LICENSE-MIT`, `DATA_SOURCES.md`, `.gitignore`, `.github/`
- `scripts/dev/adr_drift_scope.py`, `tests/dev/test_adr_drift_scope.py`
- `scripts/dev/check_prompt_examples.py`, `tests/dev/test_check_prompt_examples.py`

---

## Keeping this map current

- **New ADR:** add its row in the same commit. The check fails until you do.
- **Module moved or renamed:** the check reports the stale path; update the row in the same commit. The planned src layout refactor (`scripts/` pipelines into `src/offline/`) will change many rows at once.
- **New module with no ADR:** the run lists it as not covered. Add it to an ADR's row, or to "Paths with no ADR".
