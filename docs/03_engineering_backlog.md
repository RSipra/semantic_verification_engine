# Engineering Backlog

## Now / Next
1. Pipeline orchestrator, full chain only (§8; pending design change #4) — done Dec 2026 (§8; the smoke-test change and design change #4's docs remain)
2. ~~First full book run, through the orchestrator~~ — done 11 Dec 2026 (`run20261211_6887f760`, BOOK_3, 147 questions)
2a. Setup for Books 4 and 7: done except the enrichment response schema (a Book 3 v3 finding); Book 3 v3's run review next (§8, "Before Books 4 and 7")
3. Hiring signal: CI on main, README (+ architecture diagram) and GitHub profile (§13; Execution plan, Sprint 2.5)
4. Narrow model fix, minimal FastAPI on the VM, deploy from main (§3, §10; Execution plan, Sprint 2.5)
5. ⏸ Deliberate pause. After it: model contract stage (2.6), validation pipeline v0 (2.7), claim decomposition E6 (2.8), stateless runtime + Cloud Run (2.9)
---

## 1. Testing
- [ ] Controller unit tests (turn lifecycle, scoring)
- [ ] Integration test: full game loop (mocked input)
- [ ] SessionReport serialization roundtrip test
- [ ] Edge case replay runner for evaluator regression
- [X] llm_service test suite rewritten for google-genai (fake client, real SDK/httpx errors, classifier + cascade + warmup signals,   status-code contract test) — PR #10
- [X] **Offline pipeline test suite** (Nov 2026) — replaces the four untracked scratchpads:
  - `tests/pipelines/conftest.py`: fake API responses, plain logger, session-scoped Prefect test backend
  - `test_pipeline_helpers.py`: response guard, token metrics, template token count, JSON extraction, quarantine builder/writer
  - `test_generate_questions.py`: `get_chapters`, lineage stamping, and the real flow offline (happy path with lineage end to end, five call-level failures, all-rejected, partial rejection, circuit breaker)
  - `test_enrich_questions.py`: helpers, `convert_to_dto`, lexical flow (happy path, rejection, eight call-level failures with receipt accounting), semantic pass chained onto lexical output
  - `tests/core/test_telemetry.py`: call-entry consistency validators
- [X] **Corpus package tests** (Nov 2026) — `tests/corpus/`: corpus record models, qualify_corpus, sampling (select/show/promote), evidence files, references, preflight
- [ ] **Test suite cleanup PR (runtime)** — pre-existing failures unrelated to the SDK migration (establish a green baseline before the offline refactor):
  - 6 files fail at collection: stale imports from moved modules (`test_experiment_prompt`, `test_gamecontroller`, `test_gameview`, `test_question`, `test_trivia`, `test_warmup`)
  - `pytest.ini` sets `testpaths = tests/unit`, so a bare `pytest` (and any CI step relying on it) runs only these legacy tests and stops at the 6 collection errors. Once they're fixed or retired, set `testpaths` to every current test folder. Until then, name the folders (`pytest tests/pipelines tests/dev tests/core tests/corpus`). Blocks "CI on main" (Now/Next 3)
  - `test_structured_evaluators`: 19 failures — tests call old private names (`_check_numeric_answer` etc.); functions are now public
  - `test_player_str`: fails on Python 3.12 only (str-mixin enum formatting changed) — build expected string from `house.value`
  - `test_router::test_dispatch_log_emits_info`: expected `extra` missing the new `"stage": "router"` key
  - `test_ex_evaluator::test_ex_evaluator_with_ambiguous_incorrect_answer`: `@patch` / fixture argument order (patch args must come first)
- [ ] Run the game locally the same way the container does (`PYTHONPATH=src python src/game_app/main.py`), not only via `-m` / pytest — the container found a bug local runs missed
  - Found 22 Dec: `src/engine/startup.py` hardcodes `DATASET_PATH = "/app/data/..."` (container only), so `main.py` fails outside Docker; use `path_settings.gold_trivia_path`, which already switches between the container and local paths
- [ ] Test tidy: `_NoSleepTime` is duplicated in the two flow test files — move into `tests/pipelines/conftest.py` at a third use

## 2. Observability
- [ ] Add main and controller lifecycle events
- [ ] Add latency metrics for evaluator tiers
- [ ] Add AI judge usage metrics
- [ ] Add session analytics reporting
- [ ] Add JSONL/structured persistence layer for SessionReport / SessionAggregates
- [ ] **Integrate warmup health signal into the controller** — startup already collects `WarmupSignals` (health: OK / DEGRADED / FAILED); nothing acts on it yet
- [ ] **Manifest records the code commit and the response schema** — `git rev-parse HEAD` plus a dirty flag, and each schema's field order. Found 28 Dec (E12): the quote-first trial and E11's trial have identical manifests (same prompts and chapters, different schema), so only the commit hash in the experiments log tells them apart
- [ ] **Run-level receipt** from the orchestrator: run status, passes, questions ready, skipped (the end-of-run summary, which is only logged today). `promote_bronze` would then read the run status from it instead of combining the per-pass receipts (see its TODO)
  - Decide how the LLM entry fits `system_signals` (other components use `status`; the LLM entry is the full record with `health`)
- [ ] **Controller observability design** — what the controller consumes, per-call vs per-attempt events for the judge cascade, whether a successful fallback counts as DEGRADED, where events go
- [ ] Then generalize `WarmupSignals` → `LLMCallSignals` (event_type: warmup | judge) reusing `_classify_error` (deferred by design; see NOTE in `llm_service`)
- [ ] **Log the model's exact version per call** — the receipt names the model (`gemini-3.1-flash-lite`), but the provider can change what that name serves. Record the response's `model_version` in each call entry (generation and enrichment), and list the distinct versions in the receipt next to `models_used`. Then "did the backend model change between runs?" is a lookup, not a guess (raised by Book 3 v3's enrichment failure)

#### (Future Phases)

- [ ] Evaluate OpenTelemetry for distributed tracing once system moves toward FastAPI architecture
- [ ] Evaluate Sentry for structured error tracking post-stabilization
- [ ] Consider dashboarding/metrics layer (Grafana or equivalent) for aggregated session analytics

#### General Note
- Tooling and external observability frameworks (OpenTelemetry, Sentry, dashboards, APM tools) will be evaluated only once the system is stable, containerized, and runtime behavior is consistent.
- Current priority is core system stability, reproducible execution, and demo readiness.

---

## 3. Architecture
- [ ] Move notebook_support outside src
- [ ] **`notebook_config.py` is the de facto project path config** (`PROJECT_ROOT`, `BOOK_TEXT`, pipeline log dirs) despite its name and location — move to a core paths module with one import update across the repo; consider dropping its print-on-import. Do with the src layout refactor
- [ ] Audit runtime dependencies after notebook_support separation.
  - Generate clean production requirements.txt
  - Verify container builds using runtime dependencies only
- [ ] Evaluate migration from CLI loop → FastAPI service layer
- [ ] FastAPI service layer with startup caching + lazy loading
  - Introduce service-level startup lifecycle (model + dataset preloading)
  - Cache SBERT/LLM resources across sessions to eliminate cold-start latency
  - Convert system_signals into persistent runtime state for readiness tracking (INIT → WARMING → READY)
  - Decouple session warmup from application startup to enable non-blocking intro UX
- [ ] Introduce event-based controller logging (optional future refactor)
- [ ] **Single LLM gateway (ADR proposed)** — one core primitive owning the provider boundary (client, error classification, retry policy, observability hooks) + domain wrappers (runtime judge, offline generation). Extract the core from `llm_service` against two real callers
  - When the offline pipeline moves onto it: record the model that actually *served* each call (call entry `model`, per-record `generation_model`), not the configured one — they diverge once fallback applies
- [ ] Decide `src/core` vs `src/engine/services` location for the shared LLM core
- [ ] **Src layout refactor** (after the shared-helpers extraction, §8): move offline pipelines from `scripts/` into `src` as a library, scripts become thin entry points; target layout: `core` (system-wide), `offline` (generation, enrichment, validation, context feature layer), `runtime` (engine + game_app)
- [~] ~~Tracer lab imports shared functions from `llm_service` instead of duplicating them~~ — superseded: tracer frozen as a stage snapshot (ADR-P2-025)

---

## 4. Performance
- [X] SBERT cold start benchmarking
- [X] LLM warmup latency measurement in container
  - VM container (google-genai), cold call, n=4: 4.6 / 5.9 / 11.2 / 12.4 s (median ~8.6 s)
  - ~83 output tokens per call, so generation is negligible; variance is provider-side
    (queueing / time-to-first-token), consistent with LLM latency as a soft target
- [ ] Evaluate caching strategy for repeated embeddings
- [ ] **Gemini implicit caching** — the book run got 0 cached across 33 generation calls, as expected: prompts open with the template, and templates (768–1,684 tokens) are below the implicit-caching minimum, while chapter text varies by call within a type (run review 2026-12-11, finding 6). Trial hits came from re-sending the same chapters minutes apart. Caching chapter text needs chapter-first prompts and a chapter-major loop (E5, and the TODO in `make_api_call`), after a prompt-order experiment. Keep caching out of cost estimates until then
- [X] Optimize Dockerfile dependency resolution and layer bloat (Immediate Fix)
  - Enforce --extra-index-url https://download.pytorch.org/whl/cpu on secondary requirements installation to prevent pip from pulling default GPU/CUDA binaries.
  - Chain Hugging Face cache purging (rm -rf /root/.cache/huggingface) directly within the model-baking layer execution block to minimize disk image footprints and VM I/O thrashing.
- [ ] Evaluate migration from PyTorch to ONNX Runtime + NumPy (Post-Demo Phase)
  - Export SBERT (all-MiniLM-L6-v2) to ONNX format to drastically reduce initialization overhead.
  - Convert runtime vector operations (player vs. correct answer similarity matrices) from PyTorch tensor calls to native NumPy dot products and vector norms, permitting the total removal of the torch dependency from the container environment.

---

## 5. Gameplay / UX
- [ ] Improve MCQ rendering format consistency
- [ ] Refine evaluation disclaimer readability
- [ ] Add clearer chance-loss feedback UX

---

## 6. Evaluation System
- [ ] Tune EX semantic threshold boundary (0.3–0.5 zone) -> Review edge-case semantic failures
- [ ] Review AI judge escalation rules
- [ ] Validate MCQ semantic failure cases

---

## 7. Deferred / Exploration
- [ ] Consider streaming evaluation via FastAPI WebSocket
- Experiments (E1–E8) are tracked separately in the experiments log (~~a personal working doc, not tracked in git~~ `docs/05_experiments.md`), not here

---

## 8. Generation & Enrichment Pipelines (Phase 2)

### Done (Dec 2026)

<details>
<summary>Done items (Dec 2026)</summary>

- [x] **"Calls needing attention" list in the report** — generation: question type × chapters + failure cause; enrichment: question type × call id + cause. Lets the user decide which chapters / calls to redo. Done: every call that lost output, with location and cause, in the receipt and report (no threshold; stored as data for the targeted re-run)
- [x] **Circuit-breaker stop reason in the receipt** — a strategy aborted after `MAX_FAILURES` is currently only visible in the log. Done: `strategy_stops` in the receipt (chapters not attempted, failure streak, limit) and report; pass status PARTIAL
- [x] **Same report layout for every pass** — inapplicable items shown as n/a with the reason; one-line description per section
</details>

### Before the first book run

<details>
<summary>Done items (Dec 2026)</summary>

- [X] **Pipeline orchestrator, full chain** (pending design change #4) — a parent flow running generation → lex → semantic as subflows. —> done Dec 2026; used for the Book 3 runs (v1, v2, v3)
  - [x] Its entry point mints the run id once and attaches file logging once; flows receive the run id and no longer mint it
  - [x] Between passes: continue with whatever survived; skip a pass only when its input is empty, and log why
  - [x] Tests: happy path through the parent flow; empty generation output → enrichment not called
  - [x] Done (Dec 2026): `start_run` helper (the caller mints the run id and attaches logging); flows renamed as passes (`generation_pass`, `enrichment_pass`); passes return a `PassResult` with a `PassStatus` (enrichment judged against its input set)
  - [x] Done (Dec 2026): `run_question_pipeline` parent flow (dispatch table of passes, run status = worst of the passes, stop on an empty pass, summary line); run-level CLI helpers in `generate_questions.py` — `resolve_run_dirs` (trial folders created, real folders checked once), `add_generation_args` (shared arguments), `run_cli` (passes main's exit code through; 1 crash, 130 Ctrl+C), exit-code constants, `EXIT_CODE_BY_STATUS` (0/3/4) and `EXIT_CODES_HELP`
  - [x] Done (Dec 2026): orchestrator `main()` (arguments → folders → `start_run` → flow → exit code from the run status; exit codes in `--help`). Trial run hit Gemini 503s throughout: the failure path ran as designed (quarantine, receipt, lex and semantic skipped, run FAILED)
  - [x] Done (Dec 2026) Trial run 11 Dec (BOOK_3, FR, limit 2): SUCCESS, 5 → 5 → 5, exit 0; the run’s log file covers all three passes. (`--books BOOK_3 --tasks FR_Generation --limit 2 --trial`);
  - Skipping on empty input is required, not optional: `enrichment_pass` raises on an empty `dto_list`, so without the skip an empty generation output would crash the run instead of ending it as FAILED
  - After the run, a person decides: move to validation, halt, or re-run (manual for now; could be automated from the run status later)
</details>

- [ ] `--trial` on the orchestrator is the integrated run (real API, trial tree); each module's `__main__` becomes a trial-only smoke test
  - [ ] module `__main__`s as trial-only smoke tests, wrapped in `main()`; design change #4 status and docs
  - [ ] With the smoke-test change: generation's `main()` switches to `resolve_run_dirs` and `run_cli`; remove the import-time `mkdir` loop in `generate_questions.py` (marked TODO in the code: it creates the real folders on every import, including tests and trial runs, and hides the missing-folder check); check `enrich_questions.py` for the same pattern
- [ ] **Generation-only and enrichment-only modes are added once the full chain works**.
  - Enrichment-only is the path for legacy questions after processing (they need lex and sem, not generation), and the recovery path for a lost enrichment batch (Book 3 v3). Its input is a file of DTOs: a processed legacy file or an earlier run's generation checkpoint

- [X] **Dedicated Prefect server for the book run** (used for the book run, 11 Dec; steps in the orchestrator docstring; Ctrl+C recheck moved to the next section) — run `prefect server start` in its own terminal and point `PREFECT_API_URL` at it, instead of the temporary server each run starts. Gives a persistent UI with run history. Also fixes Ctrl+C: under the temporary server, Ctrl+C stops the server too, Prefect then fails to record the interrupt (`ConnectError: Connection refused`), and that error reaches `run_cli` instead of the `KeyboardInterrupt`, so the run exits as a crash (1) rather than interrupted (130). Recheck Ctrl+C → 130 once the server is separate

- [ ] **E6 claim decomposition** — parked until after the book run. Decision grid in `notebooks/02_research/09_claim_decomp/claim_decomposition_plan.md`; no dependency on generation blocks the book run (plan § 4), so the gates run on the book run's output

- [ ] **Enrichment response schema** (Book 3 v3 finding): an output schema per pass (lex: `question_id`, hints, `explanation`, `answer_variations`; sem: `question_id`, `semantic_entity_refs`, `semantic_lore_concepts`), so the model can't return invalid JSON or echo its input. New prompt versions with matching output rules and examples; fix the semantic prompt's invalid example; widen `check_prompt_examples.py`'s glob to the enrichment prompts. The v3 review sets the rest of the scope
  - Then decide on a retry for unparseable calls, once Books 3, 4 and 7 show whether slips remain with the schema

### Before Books 4 and 7

<details>
<summary>Done: setup for the book runs (Dec 2026 – Jan 2027)</summary>

- [X] **First book run** (11 Dec 2026): `run20261211_6887f760`, BOOK_3, all chapters, EX/FR/MCQ. SUCCESS, 147 → 147 → 147, exit 0, ~12 min, ~699k tokens (generation 582k). Losses all in generation: 2 unparseable responses (EX ch 21–22, MCQ ch 17–18), 1 rejected record (`dto_construction`, MCQ ch 13–14). Logs and receipts in git, questions in DVC (`data/08_generated.dvc`). Latency, not RPM, set the pace
- [X] **Review Book 3's evidence** — `docs/run_reviews/2026-12-11_book3.md` (losses by cause, findings, decision: accept after re-runs)
  - [X] The 2 unparseable responses: 1 confirmed (unescaped speech marks in `source_quote`), 1 unknown (error in the truncated part); the same cause confirmed in an FR trial
  - [X] The 1 rejected record: the model left out `question`
  - [X] Prompt openings: why 0 cached (Performance item, "Gemini implicit caching")
  - [X] Per-chapter coverage by question type — Book 3 v2 review (Dec 2026): uneven within a call, which led to E11
  - Quick quality read of hints and explanations → moved to Book 3 v3's run review (v1 and v2 are superseded)
- [X] **Quarantine stores the full raw response** (run review finding 3): drop the first/last 1,000-character truncation; `max_output_tokens` already caps the size. `raw_record_truncated` defaults to `False`, with a note that `True` appears only in older entries; a test that a long response is stored in full
- [X] **Fix the prompts' JSON examples** (finding 4): new prompt versions per type (FR, MCQ; check EX). Decide whether examples keep book quotes or switch to invented ones
- [X] **Structured output** (findings 1, 2, 5; E3): lean output models (only the fields the LLM writes: `question_type`, `llm_predicted_category`, `llm_predicted_difficulty`, `question`, `answer`, `source_reference`, `source_quote`, plus `mcq_options`), sent as `response_schema` when a strategy sets `json_response_schema`; drift-guard test that every output field exists on `DraftQuestion`. Rejecting empty strings in `DraftQuestion` (a schema guarantees presence, not content) was not built then: moved to the models refactor (built 17 Dec). Replaces the tracer-era schemas in `pipeline_config.py`
- [X] **Trial: fixed prompts + schema** on the chapters that failed (17–18, 21–22, 1–2; all types). Adopt if 0 unparseable, no more rejections than Book 3, quality unchanged on a quick read; else fall back to fixed prompts plus a quoting instruction. Book 3 is the baseline (2/33 calls unparseable, 1/148 records rejected)
- [X] **Curly quotes in transit + truncation guard** (trial finding: with the schema, a straight `"` in dialogue silently truncated `source_quote`): `curl_double_quotes` on the prompt copy in `prepare_prompt` (corpus on disk unchanged); `straighten_record_quotes` right after the generation parse; a round-trip test links the pair. A `source_quote` ending in `,` or `:` is quarantined as `truncated_quote`. Trial: 0/18 calls unparseable, 0/91 records lost (run review, Follow-up)
- [X] **Manifest records the prompt-build text transform** (follow-up to curly quotes in transit): the model now sees each chapter with curly double quotes, not the corpus file's exact text. Record the transform in the run manifest (e.g. `source_text_transforms: ["curl_double_quotes"]`) so a run states what the model saw; test that the manifest carries it.  Done 21 Dec 2026: `scope.source_text_transforms`, from `SOURCE_TEXT_TRANSFORMS`
- [X] **Re-run Book 3 in full (v2)** (done 21 Dec 2026: `run20261221_7686d4d2`, 162 → 162 → 162; review `docs/run_reviews/2026-12-21_book3.md`, ~~decision pending~~ not promoted) on the adopted setup, after the output and staging change (replaces the two gap re-runs and the Book 3 migration, decided 17 Dec; run review, Decision): `--books BOOK_3`. v1 (`run20261211_6887f760`) is not promoted and stays the baseline. ~~Then promote v2, `dvc add data/08_generated` and `dvc push`~~
- [X] **Models refactor** (pending design change #9 C): one Bronze class per format with source-neutral names (delete `LegacyStandard` / `LegacyMCQ`), `VALIDATION_REGISTRY` without the source level, rename `BaseQuestion`, enforce or reword `llm_predicted_category` / `llm_predicted_difficulty`; reject empty strings in `DraftQuestion` (#9 C item 8); tests. Confirm Book 3 records hold no class names first. Done 17 Dec: `BronzeStandard` / `BronzeMCQ`, `EnrichedQuestion`; category and difficulty enforced; blank core fields rejected; new `tests/core/test_models.py` and `test_enforce_schema.py`
- [X] **Output and staging** (#9 A): one file per pass per run; `checkpoints/` · `output/` · `bronze/` with the last pass chosen by position in `steps()`; `promote_run.py` (4 checks, move, `promotions.jsonl`) with tests on invented data. Done 21 Dec: `scripts/pipelines/promote_bronze.py` (8 checks, dry run, run status in the ledger); policy in `data/README.md`; Book 3 v1 in `superseded/`
- [X] ~~Migrate Book 3~~ dropped (17 Dec): the full v2 re-run writes straight into the new layout
- [X] **Questions per chapter** (E11, decided 24 Dec): one chapter per call for Books 4 and 7. Restores the strategy's 4–6 per chapter; about double the grounded EX per book
- [X] **One chapter per call as the default** — done 30 Dec (PR #17): `DEFAULT_BATCH_SIZE = 1`, used by the CLI, `generation_pass` and the flow; tests pin it
  - [X] ADR-P2-028: one chapter per call (E11, E13), the quota enforced by structure; linked from ADR-P2-004's Consequences
- [X] **Two chapters per call, prompts say "4–6 per chapter"** — tried 29 Dec (E13), **not adopted**: fails the rule at `minimal` (2 of 9 thin-chapter cells) and at `high` thinking (5 of 9; balance fixed, totals short for EX and MCQ; thinking adds about 29k output-billed tokens per 6 chapters). One chapter per call stays. Prompts kept at tag `exp/two-per-call-trial`. Original notes:
  - Trial: the same chapters (7–10, 17–18) at two per call (9 calls); compare with the one-chapter trials on coverage per chapter, repeats within a type (`check_duplicates.py`) and EX stretching; also record failed calls and retries per call
  - Decision rule, set before running: adopt if the thin chapters (7, 9, 17) get within 1 of the one-chapter count per type, no new repeats within a type, and EX stretching is not higher; otherwise keep one chapter per call
  - Order: planned next, after the quote-first PR and before the Book 3 re-run, as its own experiment and PR, so only one thing changes at a time; the winning setup is used for Books 3, 4 and 7
- [X] **Quote-first schema and aligned prompts** (E12; branch `exp/ex-grounding`, adopted and merged 29 Dec: EX major 7% over rounds 2 and 3)
  - [X] Schema order `source_reference, source_quote, answer, question` (`fe697282`): EX major stretching 29% → 9% in two trials (not blind)
  - [X] Prompts aligned with the schema: EX v0.3, FR v0.5, MCQ v1.3 — goals no longer ranked, plus a ranked priority list (grounded, verbatim and complete, short, good question, quantity); procedure order kernel → source → quote → answer → question; quote = the fewest sentences that state the kernel (FR/MCQ usually 1–2, EX usually 1–5), up to 3 complete-sentence passages joined with ` [...] ` when the kernel is stated in separate places (pending design change #10); output format and example keys in schema order; one example shows a marked splice, the others a single passage; examples from Books 1, 2, 5, 6 only (four come from Books 3, 4, 7); FR example categories in its list. Remove the TODO in `response_schemas.py`
  - [X] Trial (done 29 Dec: `test20261229_0dd3e31c`; EX major 4%, no runaway, count held; 11/60 FR/MCQ answers not in their quote, see E12 round 2) (same chapters, one chapter per call, all types) against `test20261228_93fc87fd`: quote length (>3 sentences, >1,000 characters), question–answer mismatches, EX major; share of spliced quotes, and whether each part is complete, verbatim and in chapter order; questions per chapter and category spread (the cost of the priorities). Then merge into main
  - [X] FR v0.6 / MCQ v1.4: a name answer (or a speaker) must appear in the quote, spliced in if it sits apart from the description; trial on the same set. Done 29 Dec (`test20261229_7e815379`): ungrounded FR/MCQ 11/60 → 9/59; the same facts still fail although every name is in its chapter (E12 round 3)
  - [X] Then a deterministic answer-in-quote check (name variants allowed; flag, don't reject), run on rounds 2 and 3 to gauge what the prompt rule alone fixes. Dev script first (`scripts/dev/check_answer_in_quote.py`, tests ready); in the pipeline it belongs in validation, as a deterministic tier before the LLM judge, not in generation. Done 29 Dec: `scripts/dev/check_answer_in_quote.py` on main, matches the reading (11 and 9). A run-review step, not a data field; in validation only if the judge misses these cases
  - [X] Shuffle `mcq_options` in code after parsing: the answer's position is skewed in both rounds (first option 15/30 in round 3), toward a different option each time; the answer still matches by text
  - [X] Fix the `prompt_id` drift found in round 2 (amended prompts commit; a test now checks each `prompt_id` against its file name); merged into main
  - [X] ~~If major stays above target: EX v0.4 grounding rules (every reason stated in the quote; skip kernels whose *why* isn't stated)~~ not needed: EX major 7% over rounds 2 and 3
  - [X] **Quotes that stop mid-sentence: the review check** — checked 1 Jan on E12 rounds 2 and 3 (174 quotes): a part is flagged when it doesn't end in `.` `!` `?` `…` `--` or `—` (closing marks allowed after them). Every real cut-off was the model stopping at a semicolon and dropping it, with the answer still in the quote; one false flag (heading text with no punctuation in the source); no misses among quotes ending on an abbreviation or on speech. Run on each book's output in its review (`scripts/dev/check_quote_endings.py`).
- [X] **Oversized-quote guard** (E12: one FR quote ran to 13,362 characters with quote first; normal max 435): quarantine a `source_quote` above a limit (about 1,000 characters) as `oversized_quote`; a new `FailureMode`, a check in `process_and_save_response` next to the truncation guard, tests. Needed whatever the prompt trial shows: it was 1 in 84, so a clean trial can't prove it is fixed
</details>

- [X] **Book 3: v3 or keep v2** — decided 29 Dec: **v3**, a full re-run on the final setup (quote-first schema and its prompts, one chapter per call; two per call tried in E13 and not adopted), so Books 3, 4 and 7 share one setup. v2 is not promoted and stays the comparison
  - [ ] Run Book 3 v3 (`--books BOOK_3`) — ran 1 Jan (`run20270101_826b6bcf`): 309 → 308 → 288, PARTIAL (lex lost one MCQ batch of 20); then its run review with the run-review checks above; promote, `dvc add data/08_generated`, `dvc push`
- [ ] **Books 4 and 7: preconditions**
  - Certified corpus covers BOOK_4 and BOOK_7 (preflight only passes certified chapters); certify them first if not
  - A `--trial --limit 2` per book against the dedicated server
  - Token-per-minute and daily limits: longer chapters mean larger prompts, so check TPM, not only RPM
  - Run one book per run (`--books BOOK_4`, then `--books BOOK_7`)
- ~~Decision (revised 15 Dec, run review 2026-12-11): the review found a systematic parse-failure cause, so Books 4 and 7 run **after** the structured-output trial, on whichever setup it selects. Book 3 is the baseline; Books 4 and 7 give the rates under the new setup~~ — superseded: the structured-output trial is done and adopted
- [X] **Ctrl+C → exit 130 under the dedicated server** — recheck on a trial run (under the temporary server it exits 1, see the server item)

### After the book runs
Not blocking Books 4 and 7; do these once the book runs are in.
- [ ] **Quotes that stop mid-sentence: needed in the pipeline?** — decide after Books 3, 4 and 7: rare and mild → drop; frequent → `scripts/dev/` with tests, or a flag in the pipeline.
- [ ] **Drift check** — milestone trigger (`docs/README.md`, Drift check), run after the book run to use a quiet API window: `python scripts/dev/adr_drift_scope.py f69c64a` for the scope, compare, fix or schedule, add a row to the drift-check log. Include:
  - **Pending design change #2 (structural gate at the producer):** implemented in code. The semantic pass builds `BronzeStandard` / `BronzeMCQ` (the classes `core/models.py` labels the Bronze gate) through `output_dto`, with failures quarantined; the book run passed 147/147. Mark it implemented in `04_pending_design_changes.md` with the date and evidence
  - Its remaining doc actions: amend ADR-P2-011 (still places schema enforcement at the Silver entrance); design doc — invariant "every route into Bronze runs the structural gate", Figure 5, and the Bronze row of the data-tier table ("Raw / Ingestion & Schema Check" is pre-decision)
  - Check whether records carry `data_tier = bronze`, and whether the field is updated as records move tiers (pending doc, amendments)

- [ ] **Run-review checks for Books 3 (v3), 4 and 7:** coverage per chapter; duplicates (`check_duplicates.py`, below); quote endings (`check_quote_endings.py`); answer-in-quote (`check_answer_in_quote.py`) against the baselines from E12 (FR/MCQ answers not in their quote about 15%; EX major about 7%, by reading). Read every flagged record; a rate that moves a lot between runs is a drift signal
- [ ] **Duplicate check script** (`scripts/dev/check_duplicates.py`, tests ready): the tracer's deduplication per chapter, for run reviews (Book 3 (v3)'s review needs it)

### Open decisions
- [ ] **Quote by reference (sentence ids)**: trigger: quote parse failures or truncated quotes continue after the curly-quote change. The model cites numbered chapter sentences; code fills `source_quote` from the chapter, so quotes are verbatim by construction (no escaping, no splicing). Large change: prompts, sentence splitter, schema, tests

- [ ] **Handoff between passes in the orchestrator: in memory or file-first?** Pending design change #1 makes files the default handoff. Passing DTOs in memory is what exists today and is less work, but it would give two handoff paths, and a mismatch between what a pass read and what is on disk would be hard to trace. Reading a lex checkpoint back also needs `retrive_dto_from_jsonl_file` to build more than `DraftQuestion`. Decide when building the orchestrator.

- [ ] **Prompt + strategy versioning — which marker is authoritative.** `prompt_id` is now the version recorded in receipts and stamped on every record (commit c92b617), replacing the prompt filename.

  The remaining question is which should be the single source of truth: `prompt_id` or the filename. The safer approach is to make `prompt_id` authoritative and derive the filename from it. That way, a mismatch fails immediately when the code loads, rather than silently changing the version recorded in receipts.

  The downside is that this would require renaming the existing prompt files, and the notebooks currently reference those paths directly. Make this change the next time the notebooks are updated.

  Evidence (29 Dec, E12 round 2): the two markers drifted. `pipeline_config.py` pointed at the new prompt files with the old `prompt_id` values, so a whole trial was stamped with the previous versions and nothing caught it. Until `prompt_id` is authoritative, a test that each strategy's `prompt_id` matches its file name's version would catch this.

  `generation_strategy_version` still has no mechanism. Likely warrants an ADR.

- [ ] **Category vs. answer type — two different dimensions in one field.** `llm_predicted_category` currently mixes two different things: the **content category** (e.g. "Character Detail") and the **answer type** (e.g. "Number/Year"). These can conflict. For example, a question with the answer `47` was labelled "Character Detail", leaving no indication that the answer is numeric. The proposed fix is to split them:

  * `answer_type` is derived from the answer itself. The Phase 1 EDA classifier already identifies text, numeric, date, and year answers.
  * `content_category` is predicted by the LLM, since determining the subject category requires judgment.

  This keeps the two dimensions separate: **one is derived, one is predicted**.

  The change would affect the schema, enrichment prompt, and possibly FR evaluator routing. The evaluator currently routes based on `question_type` and ignores category, which may be because the current category field is unreliable. Resolve this during prompt testing.
- [ ] **ADR-P2-024 second nested field** — a further nested field in the enrichment/validation schemas is suspected to benefit from flattening; not yet identified. ADR left open to accumulate instances.
- [ ] **`PipelineMetadata` required-vs-Optional ordering** — `lex_enrich_prompt_version` and `semantic_enrich_prompt_version` are required but only knowable post-enrichment; `generation_prompt_version` is Optional but knowable at generation. Backwards relative to pipeline sequence. Confirms why DraftQuestion needs all-Optional.
- Source attribution check in validation → pending design change #8 (`pending_design_changes.md`)
- [ ] **Validation judge: grounding wording** (pending design change #10) — the tracer judge's "anchored in source quote only, no external lore" would fail quotes that need context to read. The line instead: the quote must state the answer's claim; the question may supply context (who a pronoun refers to, who a scene is about). Test: if the context were wrong, would the answer change? Calibrate on hand-graded cases, including a question that names a character the quote refers to only by pronoun. Use the same wording in EX v0.4 if it is needed
  - Pending the aligned-prompt trial: its records are the first written under this line, so take the calibration cases from it, and settle the wording once its results are read
  - Calibration cases: the records `check_answer_in_quote.py` flags (labelled "the quote doesn't state its answer"). If the judge catches them, no deterministic tier is needed in validation
- [ ] **Validation judge: verbatim `source_quote`** (RAG triad design) — the judge gets the full chapter (one call per chapter's records) and rates the quote against it. A deterministic check, matching each spliced part against its chapter (whitespace normalised, quote marks kept), starts as a dev script run in run reviews, to check the judge
  - Calibration cases: a pronoun swapped at the start of a spliced part (E12 round 3), speech marks added around heading text (round 2); both cosmetic. The case that matters is a made-up or heavily reworded quote the judge accepts
  - Move the check into validation, before the judge, only if the judge misses cases that matter. The generator and the judge may come from the same model family, so their mistakes can be correlated

### Validation gaps (enrichment fields)
- [ ] **Carry the tracer's enrichment audit into `qa_validation`** — the LLM Judge pass on hints, explanations and answer variations exists as tracer notebook work (§ 3.4) and does not run on pipeline output, so pipeline-generated hints have had no audit. See notebook § 3.4.1 for the three failure modes and what catches each.
- [ ] **Spoiler check** — string containment of `answer` / `answer_variations` in any hint. Cheap, unconditional, and the failure a player notices first.
- [ ] **About-ness check** — SBERT similarity floor between each hint and its question. SBERT already runs in `qa_validation`. Catches hints generated about the wrong question within a correctly id-matched batch — a mode that scales with batch size and that `syn_id` reconciliation cannot see. Threshold needs calibrating against a real batch before it enforces anything.
- [ ] **Prompt constraint (lex enrichment)** — hints describe the answer's role in the scene and do not assert verifiable properties of it. Removes the false-claim category rather than detecting it; the LLM judge is a coherence verifier, not an arithmetic one, and would pass a false numeric claim.
- [ ] **Numeric-claim check depends on `answer_type`** — only meaningful where the answer is a number, so it is gated by the taxonomy split above.

### Artifact storage
- [ ] **Directory layout** — move to per-run folder for operational artifacts: `07_pipeline_logs/runs/{run_id}/` holding manifest, log, receipt. Generated questions stay in `08_generated/` (data vs. metadata have different lifecycles; logs may be pruned, data is consumed downstream).
- [X] **Job-level log** one row per API call: `job_id`, `batch_id`, `run_id` model, versions, token breakdown, `finish_reason`, hyperparameters, timestamp, question count. Delivered as `{run_id}_{llm_pass}_calls.jsonl` (commits 7–8), with `GenerationCallEntry` / `EnrichmentCallEntry` in `core/telemetry.py` as the shapes. Per-pass rather than one appended file at top level, since `llm_pass` in the filename is what stops one pass overwriting another. The receipt derives its totals from this file at write time, so the two levels cannot disagree.
- [ ] **Run-level delta report** — reconcile planned (manifest) against produced (questions jsonl) against accounted (calls jsonl). The receipt's record counts are a breakdown, not a check: `records_rejected` is derived as the remainder, so the identity cannot disagree with itself. Comparing against what actually reached disk is the only check that can fail.
  - **Per-chapter coverage by question type** — the gap the loss accounting cannot see. A generation call sends a batch of chapters (default ~~2~~ 1, ADR-P2-028) in one request; if it succeeds but every question cites one chapter, the other chapter gets no questions of that type, yet nothing was *lost* (generated = written + rejected still holds), so the call never appears in "calls needing attention". Check: count written questions per chapter (via `source_reference`) per type against the chapters each call was sent (`source_files`). `source_reference` is the LLM's claim (ADR-P2-027, option A), so treat a gap as a signal to inspect, not as accounting. Raised Dec 2026 while designing the attention list; for the first book run, check it in the review notebook (a group-by over the questions file) and let that decide whether it earns a place in the report
- [ ] **One questions file per run** (`{run_id}_generation_questions.jsonl` via `build_run_artifact_path`) instead of one per call; records already carry question_type, syn_id, source_reference. Update enrichment's standalone input and the report's output-artifacts line
- [ ] **Master run summary across passes** — built with the orchestrator (pending design change #4); per-pass reports stay until then

### Code TODOs
- [X] **Migrate pipeline LLM calls to google-genai** (done Nov 2026; `probe_api.py` — confirm) — `generate_questions.py` (rebuild the 503-only retry policy without `google.api_core.retry`) and `probe_api.py` (redesign around the new retry approach). Ideally on the shared LLM core (see §3). Unblocks removing `google-generativeai` (§9)
- [ ] **Cross-strategy pacing gap** — rate-limit delay only paces within a strategy (`i` resets per question type), so the first job of each strategy fires immediately after the previous strategy's last call. Limits are per-key across all calls: loop position ≠ time since last call. Proper fix: elapsed-time pacing at every call site. Low priority at 10 RPM. (TODO also in `generate_questions.py`)
- [X] Rename `fr_master_prompt._v0.2.txt` — stray dot before `_v0.2`
- [X] **Enrichment writes no log file** — only generation calls `configure_file_logging`, so enrichment's Prefect output reaches the UI and terminal but nothing on disk. Belongs to the orchestrator, which should set logging up once for all three passes, same as the manifest.
- [ ] **Enrichment writes no manifest** — generation does. An enrichment pass's plan is the previous pass's receipt, so there is nothing new for a per-pass manifest to declare; one run-level manifest covering all three passes is the orchestrator's job. `save_run_manifest` would also currently crash on an enrichment strategy — it pops `json_response_schema` by name, and enrichment configs carry `input_dto` / `output_dto`, which are classes and not JSON-serializable.
- [ ] **`retrive_dto_from_jsonl_file` is only called with a hardcoded path** and builds `DraftQuestion` only, so it reads generation output and cannot reload a later pass's checkpoint. Both block `--resume`.
- [ ] Rename `retrive_dto_from_jsonl_file` → `retrieve_...` (typo)
- [ ] **Extract shared pipeline helpers** into a neutral common module (builder, write_quarantine, append_jsonl, check_response_usable, calculate_token_metrics, make_api_call, receipt/report). After the first book run. In the same refactor:
  - move the manifest to the orchestrator: one run-level manifest, `save_run_manifest` taking a pre-built plan dict (pending design change #4)
  - add a `record_call_failure` helper for the repeated call-level failure block (quarantine entry + call entry + log), designed from the real branches in both pipelines
  - `create_run_report` crashes if the output folder is not under `PROJECT_ROOT` (tests patch it) — make the path display robust
  - rename `chunk` → `batch` (pending design change #7) and enrichment's `total_processed` / `total_quarantined` → `total_generated`-style names to match generation
- [ ] **Generation flow refactor** — break the long call-loop body into helpers (e.g. `run_generation_call` returning an outcome), so the flow keeps only pacing, circuit breaker and the call
- [ ] **One source for call ids** — `process_and_save_response` takes run/batch/call ids as parameters *and* in `full_metadata["identifiers"]`; read them from `full_metadata` only. Do with the flow refactor
- [ ] **Read the calls file back into models in `save_run_completion`** — it currently `json.loads` each line into a plain dict, and every receipt helper (`_aggregate_*`, `_by_question_type`, `call_loss_row`) reads dict keys. No recorded reason for dicts; validating each line as `GenerationCallEntry` / `EnrichmentCallEntry` (one pass per calls file, so `is_generation` picks the model) gives attribute access, type checking and a loud failure on a corrupt line. Safe under pending design change #3: the calls file is same-run, same-code data, where a loud failure is wanted (`extra='forbid'` only matters across code versions). Not done in the attention-list commit because it changes every helper and the dict-built test fixtures. Do with the receipt-as-model change / shared-helpers extraction
  - In the same change, move question types from plain strings to `QuestionType`: the flow's `question_type = config['file_prefix']` and the receipt helpers' question-type hints and keys, which are `str` today because `json.loads` returns strings. `QuestionType` is a `str` enum, so nothing breaks meanwhile; this is about accurate hints and Pylance checks. Raised Dec 2026 with the circuit-breaker stop reason.
- [ ] **Call metadata redundancy** — `full_metadata["source_files"]` (joined string) duplicates the keys of `source_chapter_sha256`; check readers before removing
- [ ] **Record API attempts per call** — retries (SDK 503 retry + Prefect task retries) are invisible in the calls log and receipt. Add `attempts` (Prefect `run_count`) to call entries, `api_attempts` to the receipt. SDK-level attempts are not reported by the SDK
- [ ] **`llm_pass` on every pipeline log line** — lex and semantic enrichment share one flow, so logs are ambiguous; add it to the LoggerAdapter context + log format
- [ ] **Targeted re-run** — generation: specific chapters per question type; enrichment: feed back quarantined record_ids. Design from the book run's evidence. Input: the receipt's `calls_needing_attention` list, stored as data (lists, counts, cause dicts) rather than display text for this reason; `call_id` joins to the quarantine file for record ids. Manual re-runs first (`--tasks … --chapters …`); automate once the book run shows which interventions are actually made
- [ ] **Copied-example guard** — at generation, quarantine a record whose `source_quote` or question matches a prompt example (exact or near). A copy passes grounding when the example's chapter is in the run. Seen once in E11's trial (an EX example from another book copied, question and answer). Needed before runs that include an example's chapter (Books 1, 2, 5, 6 with the examples chosen for EX v0.3 / FR v0.5 / MCQ v1.3); rotating examples per run only if copies turn out common
- [ ] **Prompt-file validation at load** — required placeholders present, no unknown placeholders. Due now: the aligned prompts (EX v0.3, FR v0.5, MCQ v1.3) are the next prompt change. Deferred to the next prompt change: today's prompts ran in trials, `prepare_prompt` already checks the required placeholders, and the manifest records each strategy's `prompt_id` and file
- [ ] **Enrichment module docstring** — the "Failure handling" section lists behaviour not implemented (retry of the missing-id subset); align it with the flow docstring
- [ ] **Thematic questions** — `source_reference` becomes `list[str]` (a `mode="before"` validator coerces old single strings so Silver rows of both shapes read the same); update prompts, response handling and readers. Needs theme certification first (§12)
- [X] Generation failure branches — call-level and record-level quarantine, call entries with `failure_mode`, accounting identity, rejection-rate warning, circuit breaker (Oct 2026)
- [X] **Question lineage** (ADR-P2-027, Nov 2026) — each question carries `corpus_id` and the certified sha256 of every chapter in its call

### Verification debt
- [X] pytest for the telemetry models and failure branches — both pipelines' failure branches run offline in `tests/pipelines` with fake responses (Nov 2026). The old-SDK concern (`.text` raising when there are no parts) no longer applies: google-genai returns `None`, and the guard checks it
- [ ] `save_run_completion` accounting against a fabricated calls file (unit level) — currently covered only through the flow tests

## 9. Dependencies & Security

### Done
- [X] Runtime LLM service migrated to `google-genai` (PR #10); runtime `requirements.txt` switched (`google-genai==2.30.1`, `pydantic==2.14.1`)
- [X] Dependabot: urllib3 2.8.0, dulwich 1.2.9, tornado 6.5.9, Mako 1.4.2 (#294), hydra-core, apprise 1.11.0 (#298)
- [X] **Removed `google-generativeai`** (Nov 2026, Closes #1) — offline pipeline migrated, tracer lab API call swapped (ADR-P2-025)
- [X] datasets removed + orphaned multiprocess / xxhash, fsspec / gcsfs 2026.6.0, google-cloud-storage 3.17.1 (#292, #293)
### Open
- [ ] Revisit the `protobuf==5.29.6` pin in runtime `requirements.txt` (kept at 5.29.6 when the old SDK was removed)
- [ ] **Next main-based image:** torch 2.13.0 security pin (in main's Dockerfile) and transformers 5.10.0 (main's `requirements.txt`) — not in the current deployed image; verify SBERT parity before shipping
- [ ] Lockfile for dev and runtime requirements (`.in` + pip-compile / uv) — `pip freeze` captures venv drift; runtime transitive deps are unpinned
  - `requirements-dev.txt` is a hand-maintained full freeze; range pins (GitPython, mistune, soupsieve) become exact pins then
- [ ] Dependabot CI side quest — automated per-package update PRs with checks, so updates are review-and-merge
- [ ] Align Python minor version between dev venv (3.12) and runtime image (3.11)
- [ ] Orphans in `requirements-dev.txt`: h2, aiohttp-retry, nltk, hf_transfer
- [ ] Dockerfile: drop obsolete `HF_HUB_ENABLE_HF_TRANSFER=1` from the model-download step; simplify `pip install torch torch==X` to `torch==X`
- [ ] Legacy headers on `docs/archive/` and `scripts/research/` files still importing the old SDK
- [ ] Commit scopes: `pipeline` (singular) from Dec 2026; earlier commits use `pipelines`. Keep `pipeline` going forward
- [ ] **Code style: Ruff format** in `pyproject.toml` (double quotes by default, single quotes when the string contains `"`). One-off reformat in its own commit; add that commit to `.git-blame-ignore-revs` so `git blame` skips it
---


## 10. Deployment

### Done (Oct 2026)
- [X] Deployed `sve:tracer-genai-20261017` — minimal-change hotfix on the existing tracer code (google-genai `llm_service`, requirements swap, `types.py` → `game_types.py`); smoke-tested locally and on the VM
- [X] Fixed latent `game_app/types.py` stdlib shadowing (exposed when the old SDK's startup side effect was removed)
- [X] Added `deploy/` record: `DEPLOYMENTS.md`, per-image freeze files, history backfilled (Phase 1, original tracer, dep-updates-ux); code snapshot archived in `data/10_backups` (DVC)
### Open
- [ ] **Validate main in a container build** — main's changes since the tracer (game_app refactor, observability, `core/models.py`) fail at startup against the production parquet; needs validation before the next main-based image
  - Cause found (Dec 2026, against the runtime fixture): since `3f7aac6` ("generation DTOs now build the schema chain"), `GenPipelineMetadata` is the root of every tier, so Gold / runtime models require `generation_model`, `generation_pipeline_id`, `generation_strategy_version`, `timestamp`, `lex_enrich_prompt_version`, `semantic_enrich_prompt_version`. All 6 records in `tests/fixtures/validated_runtime_df_sample.parquet` fail on exactly these, so the validated dataset is empty. Legacy records can never have them
  - Contradicts "Gold = lean projection without metadata". Fix in Execution plan Sprint 2.5 (narrow model fix); confirm against the production parquet on GCS
- [ ] Replace temporary `phase2_tracer_deploy/` staging with a direct build from `src/` + `requirements.txt` once phase 2 settles (staging drifted: `core`, Dockerfile torch pin)
  - Until then: sync the Dockerfile into staging along with `src/` and `requirements.txt`
- [ ] Add `.dockerignore`: `*.egg-info`, `__pycache__`, `mvp_phase1`, `notebook_support`
- [ ] VM cleanup once the new image is proven: `docker rm sve-runtime`, `docker rmi semantic-verification-engine:latest`
- [ ] Consider `--restart unless-stopped` for the runtime container
- [ ] Standing practice: tag images with commit hash + OCI revision label; one `DEPLOYMENTS.md` entry + freeze file per deploy
---

## 11. Notebooks & Research
- [X] **Tracer lab** (`tracer_nlp_lab_v0.py`) — frozen as the tracer-stage record (ADR-P2-025): tracer-era DTOs vendored, only the API call swapped to google-genai
- [ ] **Runtime demo notebook** (`00_runtime_evaluation_walkthrough`) — tightly coupled to the lab; delink (warmup + judge → `llm_service`, drop the gRPC cleanup cell) (confirm status)
- [ ] Other research notebooks on the old SDK — mark legacy (they make no API calls now that the old SDK is removed)

---

## 12. Corpus (ADR-P2-026)

### Done (Nov 2026)
- [X] Corpus record contract (`corpus_models`), `qualify_corpus` (profile), sampling CLI (`select` / `show` / `promote`), preflight wired into generation; corpus `680db04cf48248ce` certified; ADR-P2-026 + spec accepted

### Open
- [ ] **stderr for refusals and warnings** across `qualify_corpus`, `sampling select/show/promote` and preflight; tests read messages from `.err`
- [ ] **`promote --recertify`** — designed (date changes on every promote; reason in the commit message), not built
- [ ] **Per-book certification** (trigger: adding the next book) — re-certify the full record but only review the new book; needs book-level hash, sampling seed from the book hash, evidence files per book
- [ ] **Theme certification** (trigger: first thematic run) — record + review for theme files; clearer preflight message for themes
- [ ] Next sampling round: split the `iqr_outlier` label into `iqr_short` / `iqr_long` (truncation vs merging)
- [ ] Decide whether the `superseded` status stays
- [ ] Generation strategy takes paths from the corpus record rather than a separate config
- [ ] Corpus onboarding checks (later): garbled-text heuristic (e.g. book 7's mis-encoded dashes), chapter heading vs filename cross-check, per-chapter length bounds
- [ ] **Paragraph structure is inconsistent**: each chapter file is one line. 59 of 96 chapters separate paragraphs with U+3000 (ideographic space); in the rest, some paragraphs are joined with no separator. Affects sentence splitting, quote grounding and quote-direction detection. Restoring line breaks: mechanical where U+3000 marks them, not elsewhere; either way the corpus is re-certified. A separate piece of work

---

## 13. Docs
- [ ] **Architecture diagram** — show the corpus trust boundary (certification + preflight gate before generation) and question lineage at subsystem level
- [ ] Backfill ADR-P2-020 to P2-024 into the design doc's P2 ADR table
- [ ] Rationalise ADR statuses against the current Phase 2 state — some may be obsolete. Includes adding `Implemented (date)` to built ADRs (status vocabulary in `docs/README.md`)
- [ ] **Drift found in the Dec 2026 review** (log in `docs/README.md`):
  - ADR-P2-023: describes `create_model` derivation and per-pass API schemas; the code uses an explicit model chain and JSON mode
  - ADR-P2-021: names `gold_master_id` and a publisher pipeline; the code uses `master_id`, publisher removed
  - ADR-P1-003: cites `src/ds_utils/`; now `src/notebook_support/`
  - ADR-P2-008: only partly built (no JSON formatter; runtime logging disabled): mark partial or deferred
  - ~~`json_response_schema` in `pipeline_config.py`: configured but never sent. One trial sending the lean schema on google-genai; keep it if it passes, otherwise delete the key~~ — resolved: schema now sent since the structured-output change (Dec 2026)
- [ ] **Closest peers missing from ADR options** (reviewed Dec 2026): ADR-P2-010 (Dagster), P2-011 (pandera, dataclasses), P2-009 (GCS object versioning). Check Dagster's docs before writing that one
- [ ] **New ADRs from the review:** structured output (JSON mode plus quarantine in the pipeline, native schema in the runtime judge, Instructor considered; cite the parse-failure count from receipts); agent frameworks (after a hands-on LangChain hour outside the repo)
- **Every new ADR** (standing rule, not a task; those above, and any proposed elsewhere in this backlog, e.g. the single LLM gateway): add its scope-map row in the same commit (`--check` fails until it exists) and compare at least the choice, its closest peer and the simplest option (`docs/README.md`, rules 5 and 7)
- [ ] Design doc: one sentence on why run accounting is built in rather than using an LLM observability tool
- [ ] README restructure (with the FastAPI step) — start from the skills map and landing-page options (project doc `portfolio_skills_map.md`): recruiter-first landing page, skills index, one walk-through followed all the way down
