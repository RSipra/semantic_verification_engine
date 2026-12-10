#  Execution Plan: SVE Sprints 

## Phase 1: The MVP** (Legacy)
  *Status: Completed*
  *Focus: Rules-based logic, CLI-MVP with baseline v.0 dataset, standalone container.*

---

## Phase 2: System + Intelligence
**Demo-First, Learning-Driven Execution**
*Status: Current*

This sprint plan is structured to **prove architectural viability first**, then extend capability, and only then invest in deeper internal polish where learning return is highest.

Key principles:
- Tracer bullets before polish
- Demos as validation artifacts
- Learning ROI over completeness
- CLI runtime retained intentionally
- Infrastructure changes only when justified

---

# 🔹 Phase 2 — Semantic Verification Demo (Tracer Bullet MVP)
## Phase Goal
> Deliver a playable Phase-2 demo that proves semantic answer validation works end-to-end and overcomes Phase-1 limitations using a minimal, controlled dataset.

This phase answers:
**“Does the semantic verification architecture work at all?”**

## Workflow 

Plan phase 2 sprints → Filter legacy → Normalize schema → Enrich & embed  → Generate synthetic → Validate separately  
→ Assemble Gold → Add context → Tiered validation → Release demo

## Sprint 2.0 — Phase-2 Scope Freeze & Demo Definition
**Sprint Type:** Planning / Guardrails

### Objective
Lock the smallest viable slice required to demonstrate Phase-2 semantic intelligence and prevent scope creep.

### Decisions to Freeze
- One dataset slice
- One SBERT model (off-the-shelf)
- One similarity strategy per question type
- CLI runtime retained
- Existing VM / container retained

### Explicitly Out of Scope
- Performance optimization
- Pipeline generalization
- Monitoring / agents
- Runtime refactor (FastAPI)
- UX polish

### Success Criteria
There is zero ambiguity about:
- what is being demoed
- what is intentionally ignored

---

## Sprint 2.1 — Legacy → Gold v0 (Foundational)

## Sprint Goal
Prove that legacy data can be normalized into a truthful Phase-2 contract with shared reasoning scaffolding and type-aware validation.

## Task Group — Legacy Dataset Preparation

### 2.1.1 Filter out Yes/No (YN) questions and define standard schema [Done]
**Description:**  
- Create defined schema for datasets going forward with specified data types.
- Remove YN questions from legacy data prior to Phase-2 processing.
- Strip legacy dataset to match BaseQuestion schema (with out LLM enrichment features -> hint_1, explanation and the optional fields). These will be added in the tracer by the Context Refinery.

**Acceptance Criteria:**
- All YN questions excluded
- Remaining types: FR, EX, MCQ
- Removal count logged
- Aligned with ADR-P2-019
- standard Pyndantic schema for MCQ, EX, FR questions
- Legacy dataset ready for enrichment with LLM prompting

### 2.1.2 Update generation / enrichment prompt (schema-first) [Done]
**Description:**  
Upgrade the master prompts so both legacy and synthetic questions emit Phase-2 instructional scaffolding.

**Scope:**
- Freeze schemas per question type
- Add to all prompts:
  - `hint_1` — light nudge (directional) **[required]**
  - `hint_2` — stronger cue (key concept) **[optional]**
  - `hint_3` — near-solution framing **[optional]**
  - `explanation` — full reasoning **[required]**
- Legacy run only:
  - Generate `answer_variations` based on existing question + answer text **[required for FR / EX only]**


**Validation policy**
- Absence of these fields implicitly indicates unverified or unavailable source grounding.
- No attempt is made to backfill sources in Phase 2.

This policy ensures:
- schema consistency
- semantic readiness
- zero silent data corruption

**Acceptance Criteria:**
- Generated records conform to defined schemas
- No additional enrichment logic added
- Prompt updated once (no tuning loop)

### 2.1.3 Normalize legacy data to Phase-2 schemas [Done]
**Description:**  
The question type (FR / EX / MCQ) is determined prior to enrichment and governs which fields are generated.
Use LLM to **enrich legacy questions without modifying their wording** by filling in missing Phase-2 fields derived strictly from the existing question and correct answer. The LLM generates reasoning scaffolding (`hint_1`, optional `hint_2` / `hint_3`), answer variations, and a high-level conceptual explanation. The LLM must not add new facts, rewrite the question, or fabricate source grounding; explanations must remain conceptual and source-agnostic. Fields that cannot be inferred safely are left empty.

- prevent cross contamination across hints and explanations with negative constraint to prompt: e.g. *"Hints must provide directional guidance without using the keywords found in the `answer` or `answer_variations` fields."*

**Schema mapping:**
- FR / EX → `StandardQuestion`
- MCQ → `MCQQuestion`

#### Required fields (legacy FR / EX)
- `question`
- `answer`
- `answer_variations`
- `hint_1`
- `explanation`

#### Required fields (legacy MCQ)
- `question`
- `options[]` (structured list)
- exactly one correct option
- `hint_1`
- `explanation`

#### Optional fields (legacy, all types)
- `hint_2`
- `hint_3`
- `source_quote`
- `source_reference`

> Absence of source fields implicitly indicates unverified grounding.  
> No attempt is made to hallucinate or backfill sources in Phase 2.

**Acceptance Criteria:**
- ≥95% of legacy FR / EX records pass Pydantic validation
- MCQs meet structural validity or are dropped
- Invalid records dropped (no repair loops)

### 2.1.4 Generate embeddings & validate (legacy) [Done]
[Postponed to after synthetic gen and to be done with qa_validation pipeline logic]
**Description:**  
Generate SBERT embeddings required for **offline deduplication** and **runtime semantic validation**, with clearly separated responsibilities.

#### Embedding policy

**For semantic deduplication (offline only):**
- All question types (FR, EX, MCQ):
  - Question text embeddings are generated and used exclusively for deduplication.
  - Question embeddings are **not** used for runtime answer validation.

**For runtime semantic validation:** generate in batches
- FR / EX:
  - Embeddings generated for:
    - correct answer
    - all answer variations
- MCQ:
  - Embeddings generated for all option texts (correct + distractors)

#### Acceptance Criteria
- Question embeddings exist for all records and are usable for deduplication
- All required answer / option embeddings exist (no nulls)
- All records pass type-specific Pydantic validation
- Embeddings loadable by runtime (answer / option only)

### Publishing
- Publish **Gold v0** (legacy only)
- Version artifacts (DVC)

## Sprint 2.1 Exit Criteria (Non-Negotiable)
Sprint 2.1 is **DONE** when:

- ✅ Gold v0 exists (legacy only)
- ✅ FR / EX records include answer variations, hints, explanation, and embeddings
- ✅ MCQs include structured options with option embeddings
- ✅ Optional fields do not block validation
- ✅ Prompt is reusable for synthetic generation
- ✅ Dataset loads cleanly via runtime loader

> *This sprint proves data integrity and shared reasoning scaffolding — not intelligence.*

---

# Sprint 2.2 — Synthetic Generation → Gold v1 (Expansion)

## Sprint Goal
Demonstrate that the Content Factory can extend Gold safely without fragmenting schemas.

### 2.2.1 Generate synthetic questions [Done]

**Scope:**
- 1 book
- ~5 chapters (sequential)
- Use the same upgraded prompt
- Generate:
  - FR: ~5–6 / chapter
  - EX: ~5–6 / chapter
  - MCQ: ~5–6 / chapter (structured options)

**Acceptance Criteria:**
- Grounded in source text
- Non-trivial
- FR / EX have meaningful answer variations

### 2.2.2 Validate synthetic questions [Done]

**Scope:**
- Remove semantic duplicates (within batch and vs Gold v0)
- Generate required embeddings
- Enforce strict schema validation
- MCQ distractor collision audit:
  - For all MCQs, calculate the pairwise cosine similarity of all options.
  - Constraint: If $\Delta = Sim(Option_i, Option_j) > \text{Collision\_Threshold}$, the record fails validation -> question rejected.
  - Goal: Ensure the "Semantic Gap" between distractors is wide enough to avoid runtime ambiguity.  

**Acceptance Criteria:**
- ≥95% pass Pydantic validation
- Failed records dropped (no manual fixes)
- No schema divergence
- Dataset loads cleanly

### 2.2.3 Publish Gold v1

**Acceptance Criteria:**
- Gold v1 contains legacy + synthetic
- Synthetic records tagged via metadata
- Identical schemas across sources

### Exit Criteria (Non-Negotiable)

Sprint 2.2 is **DONE** when:
- Gold v1 exists (legacy + synthetic)
- Hint and explanation schema is identical across sources
- Synthetic records are distinguishable via metadata
- Dataset still loads cleanly via runtime loader

> *This sprint proves extensibility — not semantic reasoning.*
---

# 🟣 Sprint 2.3 — Context + Tiered Answer Checking (Intelligence) + deploy [Done]

## Sprint Goal
Make semantic intelligence visible and undeniable in gameplay.

### Tiered answer validation
**Description:** 
Implement validation tiers per question type.

**FR / EX**: Exact → Fuzzy → Semantic (answer + variations)
**MCQ**: Exact → Fuzzy → Constrained semantic (option embeddings only)

**MCQ semantic rules:**
- Compare player input embedding to option embeddings only
- Accept only if:
  - similarity ≥ τ_mcq
  - best similarity exceeds second-best by margin Δ
  - check for semantic collision between options: tie-breaker policy if two distractors are semantically similar (e.g. Regulas Black, Sirius Black) -> reject question in qa_validation stage.
  - resolved option is correct

### Rebuild runtime container
**Acceptance Criteria:**
- Container builds successfully
- No infra refactor

### Deploy demo
**Acceptance Criteria:**
- CLI demo runs end-to-end
- Gold v1 loads correctly
- Semantic improvement is visible in gameplay

---

## Sprint 2.3 Exit Criteria [Done]

- Phase-1 failure succeeds via semantic logic
- MCQs accept shorthand inputs (e.g. “sirius”)
- Ambiguous MCQ inputs rejected
- Logs show which tier accepted the answer
- Demo playable end-to-end

---

# Phase-2 MVP Exit Criteria

Phase 2 is **DONE** when:
- Gold dataset exists (legacy + synthetic)
- FR / EX semantic answers accepted correctly
- MCQs tolerate typos and partial input
- Phase-1 limitation is demonstrably resolved
- Demo is playable without explanation

---

# 🔹 Phase 2 (continued) — Production Pipelines [current]

## Phase Goal
> Rebuild the tracer's offline steps as repeatable pipelines (generation → enrichment → validation) that produce a full-book Silver / Gold dataset.

## Workflow
Generation pipeline → first full book run → hiring signal + startup fix → **deliberate pause** → model contract stage → validation pipeline v0 → claim decomposition (gated) → stateless runtime + Cloud Run

Day-to-day tasks for in-progress work live in the engineering backlog (§8). This section holds the sprint order and exit criteria.

## Sprint 2.4 — Generation Pipeline + First Full Book Run [in progress]

### Exit Criteria (Non-Negotiable)
- Orchestrator runs the full chain (generation → lex → semantic) — backlog §8, "Before the first book run"
- Drift check done before the run
- First full book run complete; yield recorded per chapter and question type; a person decides: move to validation, halt, or re-run

---

## Sprint 2.5 — Hiring Signal + Startup Fix (Pause Point) [next]
**Sprint Type:** Delivery / Close-out

### Objective
Make the repo legible to a time-boxed reviewer and remove the ~63 s per-connection startup (ADR-P2-017 evidence), then pause the project deliberately.

### Scope
1. **Hiring signal**
   - CI on `main`: install, import smoke test, the suites that pass today; badge in the README
   - README evidence-first restructure + honest status line; GitHub profile update
2. **Narrow model fix** — `main` must load its runtime dataset
   - Cause: since `3f7aac6`, `GenPipelineMetadata` is the root of every tier, so Gold / runtime models require six generation-run fields (`generation_model`, `generation_pipeline_id`, `generation_strategy_version`, `timestamp`, `lex_enrich_prompt_version`, `semantic_enrich_prompt_version`) that the runtime parquet does not have. Legacy records can never have them.
   - Fix direction (decide first): runtime tiers stop inheriting the generation metadata (matches "Gold = projection without metadata"), or the fields become optional by source
   - Real-data test: `tests/fixtures/validated_runtime_df_sample.parquet` validates against the runtime models
3. **Minimal FastAPI on the VM** (ADR-P2-017 amendment, Dec 2026)
   - One long-running service loads the ML stack, dataset and LLM client once and exposes `/evaluate`
   - The CLI stays under gotty as a thin client: no eager ML imports, evaluation over HTTP
   - Check first: the CLI's import time with the ML stack removed is small
4. **Deploy from `main`**; retire the tracer snapshot image once proven

### Explicitly Out of Scope
- ADR-P2-018 (stateless controller, server-side rendering) and the Cloud Run move — concurrency is not a constraint at current traffic
- Validation pipeline v0, full model contract tests, claim decomposition

### Exit Criteria (Non-Negotiable)
- Green CI badge on `main`
- The live demo runs from `main`
- Startup measured before / after (cold and second connection) and stated in the README
- README status line: paused at this sprint, resumes at Sprint 2.6

> *This sprint ends at a deliberate pause: the system runs from `main`, and the next steps are written down.*

---

## ⏸ Deliberate Pause
Work resumes at Sprint 2.6. Sprints 2.6–2.9 are planned, not scheduled.

---

## Sprint 2.6 — Model Contract Stage [after pause]
**Sprint Type:** Foundation / Testing

### Objective
Test the tier models before building the validation pipeline on them. The validation pipeline promotes records Bronze → Silver → Gold, so it is only as reliable as the contracts it enforces. With untested contracts, a validation failure can't be traced to its cause: pipeline logic or a DTO rule.

### Scope
Tests go in `tests/core/test_models.py` (the runtime real-data test from Sprint 2.5 already lives there).

1. **Source contract tests** (source-conditional validators on `DraftQuestion` and `SilverStandard`):
   - Synthetic missing `source_quote`, `source_reference` or `syn_id` → fails
   - Legacy missing `original_question_id` → fails
   - Legacy with `source_quote = None` → passes
   - Unknown `question_source` value → fails (`QuestionSource` enum)
   - Silver: synthetic requires the RAG-triad fields, legacy requires the enrichment-audit fields; a record with neither judge prompt version → fails
2. **Real-data fixture for Silver:** a small Silver sample (from DVC)
3. **Tier transition tests:**
   - Bronze → Silver: `VALIDATION_REGISTRY` routes each (source, tier, question type) to the right model; valid records are admitted, each contract violation is rejected
   - Silver → Gold: the projection drops metadata and keeps the question / answer / variations / embeddings intact, for both sources
   - `verify_master_id` rejects a tampered `master_id`

### Open questions
- Should a legacy record that carries a `source_quote` fail, so the legacy contract is strict in both directions?

### Explicitly Out of Scope
- Collapsing `LegacyStandard` / `SyntheticStandard` and renaming `BaseQuestion` (`models.py` TODOs) — with the validation pipeline refactor (Sprint 2.7)
- Test suite cleanup beyond what blocks these tests (backlog §1)

### Exit Criteria (Non-Negotiable)
- Source contract tests pass for legacy and synthetic
- Bronze → Silver and Silver → Gold transition tests pass

> *This sprint proves the contracts the validation pipeline will enforce — not the pipeline itself.*

---

## Sprint 2.7 — Validation Pipeline v0 [after pause]

### Objective
Promote Bronze → Silver. Silver means every validation step passed and the record is runtime-ready; Gold is the lean runtime projection, without metadata.

### Design decisions carried in (Dec 2026)
- **Filter, don't repair:** failed records are rejected, never fixed (as in 2.1.3 / 2.2.2). Generation is cheap; re-running a chapter is the recovery path. Silver favours precision over yield.
- **Bronze keeps everything** produced by generation + enrichment; validation is the only filter, so Silver can be rebuilt from Bronze.
- **Semantic deduplication runs before the LLM judge** (fewer API calls):
  - Intra-batch: across question types (same trivia kernel and answer from the same chapters); survivor rule EX > MCQ > FR
  - Inter-batch: against canonical records already in Silver
- **Sources:** legacy seeds Silver once; synthetic runs are the default after. Each source keeps its own validation requirements (legacy: manual Phase-1 check + enrichment-audit judge, `source_quote` stays None; synthetic: RAG triad), as in `SilverStandard`.
- **Direction:** validation steps reuse the generation pipeline's pass machinery (call / parse layer, Prefect, DTOs), with their own judge prompts. A validation pass writes a verdict and never edits content; it retries failed calls, never failed checks.
- **Every rejection is logged** with its stage and reason code (including `duplicate_of: <id>` for dedup drops, kept separate from quality failures; clusters lost because the EX survivor failed are counted on their own).

### Open decisions (settle while building)
- Dedup unit: question text alone (2.1.4 policy) or question + answer — similar questions with different answers are not duplicates
- Incremental runs: intra-batch then inter-batch (current) or inter-batch first
- Existing Silver record vs type priority, when a new EX kernel matches an existing FR or legacy record (affects targeted rebalancing runs). ADR candidate: hard to undo once sessions reference Silver ids
- Seed legacy and the first synthetic run as one joint batch, so type priority applies instead of "existing record wins"
- Re-runs: whether to dedup against previously rejected kernels; cap re-runs per chapter (a rising duplicate rate means the chapter is saturated)
- Provenance stamp in Silver (`validation_run_id`, judge version), so a judge change shows which records to re-validate

### Exit Criteria (Non-Negotiable)
- Validation runs over the book run's Bronze and writes Silver plus a rejection log
- Yield reported overall and by chapter, question type and source, with rejection counts by stage and reason
- Rebuilding Silver from the same Bronze gives the same survivors
- The Gold projection loads cleanly via the runtime loader

---

## Sprint 2.8 — Claim Decomposition (E6) [gated, after pause]
- Runs as the gates in `notebooks/02_research/09_claim_decomp/claim_decomposition_plan.md`; Gate 0 uses the book run's output, and any failed gate ends the work.
- If Gate 4 builds the pass: an enrichment pass that adds answer parts and never rewrites the answer, plus a validation check that the parts match the validated answer (design notes: plan Appendix A.5).
- Decide whether answer parts are required or optional in Silver (ADR candidate).

---

## Sprint 2.9 — Stateless Runtime + Cloud Run [after pause, traffic-driven]
- ADR-P2-018 (stateless controller, `GameSession`, server-side rendering), then the Cloud Run move (ADR-P2-017)
- Start when traffic makes concurrency or idle cost a real constraint; one change at a time so startup gains stay attributable

---

# 🔹 Phase 3 — Runtime Intelligence Demo (MVP) [pending]

## Phase Goal
> Demonstrate that the architecture extends cleanly to support runtime intelligence without rewriting Phase-2 foundations.

This phase answers:
**“Does the design scale conceptually?”**

## Sprint 3.0 — Phase-3 Scope & Guardrails

### Objective
Define Phase-3 strictly as a **capability addition**, not a system rewrite.

### Decisions to Freeze
- CLI runtime retained
- Same Gold dataset
- Same embeddings
- Same VM / SSR deployment

### Explicitly Out of Scope
- Production hardening
- Monitoring agents
- Scale optimizations
- FastAPI refactor

---

## Sprint 3.1 — Lightweight Runtime Intelligence (Demo)
<!-- **Duration:** 4–6 days  -->
**Sprint Type:** Capability Expansion

### Objective
Introduce a new intelligence layer that qualitatively changes gameplay.

### Scope (one of the following)
- Persona layer
- Lightweight judge for ambiguous answers
- Explanation layer

### Constraints
- No refactor of Content Factory
- No refactor of Context Refinery
- Minimal logic only

### Success Criteria
A player experiences a clear qualitative difference in gameplay driven by runtime intelligence.

---

## Sprint 3.2 — Phase-3 Demo Closure

### Deliverables
- Phase-3 MVP ADR
- README update:
  - What Phase-3 adds
  - Why the architecture enabled it
- Explicit “What Phase-3 proves” section

---

# 🔹 4: Phase 2 Polish (Post-Validation, Learning-Driven)
This phase is entered **only after Phase-3 demo exists**.

## Sprint 4.1 — Context Refinery Deep Dive (Primary DS / NLP Work)
**Duration:** Open-ended, paced  
**Sprint Type:** Data Science / Enrichment

### Objective
Deepen semantic enrichment quality where learning value is highest.

### Focus Areas
- Feature engineering
- Semantic signal quality
- Evaluation metrics
- Schema discipline
- Toward Feature Store formalization

**Notes**: This is the main **data science & NLP learning phase**.

### 4.1.1 NER Integration
**Description:** 
Named Entity Recognition (NER) work is intentionally deferred to this phase -> after MVP developement.
Implement NER to extract character names, locations, and magical objects to create a "Semantic Weighting" system (e.g., giving more importance to the 'Entity' than the 'Adjective' during answer validation).

### Focus Areas
- **NER Feature Engineering**: Leveraging spaCy or Transformers to tag Gold entities.
- **Semantic signal quality**: Tuning similarity thresholds based on entity presence. If two MCQ options share a Named Entity (e.g., both mention "Black"), the Refinery should flag it for a "disambiguation prompt" or a distractor rewrite.
- **Toward Feature Store formalization**: Mapping NER tags to the Context Refinery schema.

### 4.1.2 semantic threshold calibration & SLM alignment
- fine-tune sbert model
- For FR/ EX: calibrate sbert score thresholds for ambiguous score range for answer checking (cosine similarity (tau) upper and lower bounds) with handoff to the SLM judge. 
 
- fine tune SLM judge role and feedback.

### 4.1.3 - The Hallucination Guard for MCQ
Filter the Gold dataset for semantic "Near-Misses" and factual consistency.
- **Method A (Semantic Similarity)**: Calculate the SBERT distance between the answer and each of the 3 distractors. If a distractor is too similar (e.g., > 0.95), flag it for manual review—it's either a hallucinated typo or a "trick" question that's too confusing for the player. Can allow for *tricky* MCQ: allow lower $\Delta$ margin between options (instead of rejecting as done in phase 2). Flag these questions in `qa_validation` pipeline that they require SLM intervention if the player provides ambiguous answer.
- **Method B (Entity Consistency)**: Use NER model to check if the answer and options share the same label (e.g., if the answer is a PERSON, all options should be PERSON).


## Sprint 4.2 — Content Factory Refinement (Optional)

**Duration:** Optional  
**Sprint Type:** Upstream Quality

### Objective
Refine upstream generation only if demanded by Context Refinery improvements.

### Examples
- Prompt robustness
- QA logic
- Sampling strategies
- Data quality scoring

---

# Strategic Decisions

| Decision | Rationale |
|--------|-----------|
| CLI runtime retained | UX is not the core risk |
| VM / SSR retained | Minimize refactor tax |
| FastAPI deferred | Only justified by scale/time |
| Demo before polish | Architecture must earn optimization |
| DS polish postponed | Needs downstream demand |
| Validation rejects, never repairs | Generation is cheap; Silver favours precision over yield |
| Models tested before the validation pipeline | The gate is only as reliable as the contracts it enforces |
| Minimal FastAPI on the VM before Cloud Run | Startup is the only active driver at current traffic (ADR-P2-017 amendment) |

---
