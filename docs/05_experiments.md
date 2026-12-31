# Experiments & Investigations — SVE

A log of open questions to investigate with evidence. Not the backlog (work to do),
not decisions (choices made): each entry is a hypothesis to test, with the arms,
metrics and prerequisites needed to settle it. When an experiment concludes, record
the result here and record any resulting decision as an ADR or a pending design change.

**Entry template**
- **Question:** what we want to know
- **Why:** what it would change
- **Hypothesis:** the expected outcome
- **Arms / method:** what is compared
- **Metrics:** how it's judged (same baseline across arms)
- **Prerequisites:** what must exist first
- **Status:** idea · ready · running · concluded (result + date)

---

## E1 — Tool calling in generation / enrichment vs. downstream judging

- **Question:** Is it more cost-effective and higher quality to fix problems *upfront*
  with tool calls during generation/enrichment, *downstream* with the batch RAG-triad
  judge in the validation pipeline, or with an optimised mix?
- **Why:** prevention upstream is a better eliminator than inspection — a defect caught
  at generation costs one call; caught by the judge it has already cost generation,
  both enrichment passes and a judge call. But LLM-based prevention is probabilistic,
  so inspection stays as the gate and the measure of whether prevention works.
- **Principle:** validation/verification should be as deterministic as possible.
  Deterministic prevention (code: alias tables, quote checks) — always. LLM-based
  prevention (tools) — only where it beats inspection on cost per accepted question.
  Tools return facts from our own data, never the model's own knowledge (Google
  Search grounding is excluded: answers must come from the source text).
- **Arms:**
  1. Upfront — tools during generation/enrichment
  2. Downstream — current pipeline + validation judge (baseline)
  3. Hybrid — deterministic normalisation upfront (code, no tool), judge on the rest
- **Buckets** (each a candidate tool):

  | Bucket | Tool | Hypothesis | Metric |
  |---|---|---|---|
  | Consistency / labelling | `lookup_entity(name)` → canonical name, aliases, type | labels stop drifting across batches | label variance across reruns; % canonical |
  | Self-correction (grounding) | `find_quote(text)` → per-segment found / not found | fewer ungrounded answers reach validation | grounding grade distribution (see E2) |
  | Context (hints & explanations) | `get_passage(chapter, around=quote)` | richer, more accurate hints/explanations (currently relatively weak) | judge scores on hints/explanations |
  | Fun / engagement | `get_fact(entity)`, `get_distractors(category)` | more engaging questions; better MCQ distractors | human rating; distractor plausibility |
  | Novelty | `similar_questions(text)` | fewer repeats across chapters/types | duplicate rate |

- **Metrics (all arms):** cost per accepted question (total tokens / questions passing
  validation); quality (judge pass rate, rejection rate); determinism (label variance
  across reruns of the same chapters).
- **Costs to watch:** extra calls/tokens; the guard chain needs a new branch for
  function-call responses; tools + JSON-mode output compatibility.
- **Order:** consistency + self-correction first (clearest prevention wins, mostly
  deterministic); context next (needs judge scoring); fun + novelty after core quality
  is stable.
- **Prerequisites:** validation judge results recorded per pass like the receipts.
- **Status:** idea

## E2 — Graded, deterministic source-quote check

- **Question:** Can the hand-graded source-quote rating be reproduced deterministically?
- **Observation:** the LLM does not always quote a few adjacent sentences — it sometimes
  splices `source_quote` across different sections or uses it partially. Hand grading:
  **2** = good, **1** = usable but spliced, **0** = incorrect. An exact-substring check
  would fail 1s and 0s alike, losing that distinction.
- **Method:**
  1. Split `source_quote` into segments (sentences / clauses at `…`, `;`)
  2. Normalise segments and chapter text identically (whitespace, quotes, dashes, case)
  3. Locate each segment in the chapter
  4. Score: **2** all found, in order, contiguous · **1** all found, non-contiguous ·
     **0** any segment missing. Store score + reason (e.g. "2/3 segments found; missing: …")
- **Baseline (Book 3 run, 137 distinct quotes, measured Dec 16, 2026):** 81 (59%) found
  verbatim in their chapter; 92 (67%) after collapsing whitespace. The 11 recovered are
  the model writing a normal space where the chapter has U+3000. The other 45 (33%) are
  paraphrased, spliced, or differ in other characters (dashes, ellipses): the cases this
  experiment grades.
- **Corpus facts for normalisation (Dec 16, 2026):**
  - Each chapter file is one line. 59 of 96 chapters separate paragraphs with U+3000
    (ideographic space); in the rest, some paragraphs are joined with no separator. Map
    U+3000 to a space; segment splitting can't rely on line breaks, and a sentence end
    may have no space after it (e.g. `…the end."Then…`).
  - The corpus has straight quotes only, and stored quotes are straight too (curly
    quotes exist only in transit, see E3). Normalising curly quotes still matters for
    other sources and for anything the model writes itself (stage A stored some).
- **Quote marks (Dec 17, 2026, same 6 chapters):** the model often drops or changes the
  speech marks around dialogue while keeping the words exact (drops them, or writes single
  quotes, following the prompt examples). Book 3: 4 of 34 quotes match only once double
  quotes are removed; D: 5 of 91. A punctuation difference, not a grounding failure.
- **Remediation: snap to the chapter.** Use the model's quote only to *find* the passage
  (tolerant of quote marks and whitespace), then store the chapter's own span, so every
  found quote is verbatim by construction; quotes not found are kept and flagged (grade
  0/1). First choice: RapidFuzz `fuzz.partial_ratio_alignment` (one call gives a score,
  usable as the grade, and the span in the original text). Fallback: a regex built from
  the quote's words with `[\s"“”']*` between them, searched in the original chapter. Open:
  run it in validation (with the grade) or at generation (Bronze holds verbatim quotes).
  Snapping does not catch truncation (a cut quote is real text); the generation guard does.
- **Open choices:**
  - exact vs fuzzy segment match (e.g. similarity ≥ 0.9) — calibrate against the
    hand-graded examples: pick the variant that agrees best with manual ratings
  - ~~product decision: may a spliced (1) quote be shown to players as "the source"?~~
    Decided 2026-12-29: yes, marked with ` [...] `; see pending design change #10.
- **Links:** becomes the validation gate *and* the core of E1's `find_quote` tool (the
  prevention version: the model sees "segment 3 not found" and corrects before returning).
  If E6 adopts claims, grounding can be checked per claim (claims vs chapter) instead of
  per quote segment. E10 (quote by reference) would make new quotes verbatim by
  construction; E2 would still be needed for legacy quotes.
- **Not this check's job:** a truncated quote (E3) is a real, contiguous piece of the
  chapter and would grade 2. Truncation is caught by the structural guard at generation.
- **Prerequisites:** hand-graded examples as the calibration set; chapter text access
  in validation.
- **Status:** idea (baseline measured Dec 16, 2026)

## E3 — Structured output: a lean response schema for generation

- **Question:** Does sending a lean response schema (only the fields the model writes)
  remove generation's parse failures and dropped fields, without changing what the
  questions say or how good they are?
- **Why:** with JSON mode alone, the model sometimes writes invalid JSON or leaves out a
  required key. Each unparseable response loses a whole call (about 5 questions) and
  needs a re-run. A schema constrains the output: strings are escaped by the decoder,
  and fields that aren't Optional are required.
- **History:** an earlier attempt sent the full DTO as the schema (Optionals, defaults,
  validators, metadata the model never writes) on the old SDK, and produced more errors,
  so JSON mode + prompt has been used since. The SDK is now `google-genai`; the existing
  `json_response_schema` entries point at tracer-era TypedDicts that no longer match the
  output, and `make_api_call` sends JSON mode only.
- **Baseline — Book 3 run (`run20261211_6887f760`, JSON mode, FR v0.3 / MCQ v1.1 /
  EX v0.2):** 2 of 33 generation calls unparseable, 1 of 148 records rejected (run review
  `docs/run_reviews/2026-12-11_book3.md`).
- **Causes found** (full raw responses kept locally in quarantine, gitignored, from 15 Dec):
  - *Unparseable:* speech marks from quoted dialogue written unescaped inside
    `source_quote`; the first one ends the JSON string early (`Expecting ',' delimiter`).
    Confirmed in EX, FR and MCQ. The examples in the prompts write dialogue with single
    quotes; the model sometimes keeps the book's double quotes instead.
  - *Rejected:* the model left out the `question` key (`Field required`).
  - *Prompt examples:* FR v0.3 and MCQ v1.1 examples were invalid JSON (fixed in FR v0.4,
    MCQ v1.2; EX v0.2 was valid). A `scripts/dev/check_prompt_examples.py` check keeps
    them valid.
  - *Exposure:* 36 of Book 3's 137 distinct quotes (26%) contain dialogue double
    quotes; no other field does. So the failure is regular, not rare.
- **Trial set:** BOOK_3 chapters 1–2, 17–18, 21–22, all three types: 9 generation calls
  per run, including every batch that has failed. Each stage run twice (18 calls): at
  temperature 0.7 one clean run can be luck.
  `--books BOOK_3 --chapters 1 2 17 18 21 22 --trial`
- **Stages:**

  | Stage | Change | Runs | Unparseable calls | Rejected records | Truncated quotes |
  |---|---|---|---|---|---|
  | Baseline | Book 3 (old prompts, JSON mode) | 1 | 2 / 33 | 1 / 148 | — (can't happen) |
  | A | Fixed prompt examples (FR v0.4, MCQ v1.2), JSON mode | `test20261215_8672d08b` | 1 / 9 (EX 21–22, quote from ch 22) | 0 | — |
  | A | (repeat) | run 2 | 2 / 9 (EX 21–22, quote from ch 22; EX 1–2, quote from ch 2) | 1 (MCQ 17–18; not diagnosed, did not recur in D) | — |
  | B | Prompt instruction: dialogue in single quotes | skipped | — | — | — |
  | C | A + lean schema, switchable per strategy | `test20261215_88191650` (1 run) | 0 / 9 | not recorded | **1** (EX ch 22, 7 characters, ends on a comma) |
  | D | C + curly quotes in transit | `test20261216_914dba39`, `test20261216_2b150579` | 0 / 18 | 0 / 91 | 0 |

  - **Stage A result:** 3 of 18 calls unparseable (~17%), all EX, all the speech-mark
    cause. Fixing the examples does not prevent it (EX's examples were already valid).
    EX fails most: *why* questions draw on conversations, so EX quotes carry the most
    dialogue. **EX with a quote from chapter 22 has failed in all three runs** (Book 3,
    A run 1, A run 2): the trial's built-in reproducer.
  - **Stage A side finding:** run 1 stored 45 curly quote characters in its quotes. The
    corpus has none, so the model sometimes writes curly quotes on its own, presumably
    to avoid escaping. Curly quotes are a format it already uses.
  - **Stage B skipped:** single quotes would change what `source_quote` means ("verbatim,
    except speech marks"), a hidden rule for a grounding check that doesn't exist yet.
    Kept as the fallback if C fails; if it is ever used, record the rule and normalise
    quote characters in grounding.
  - **Stage C result: the failure became silent.** 0 unparseable, input tokens identical
    to A (137,082: the schema adds no input tokens). But the decoder treats a straight
    `"` the model writes inside `source_quote` as the end of the string: the chapter 22
    EX quote came back as 7 characters, cut at a comma, with no error. Quotes also
    carried far less dialogue (21 straight quotes in stored records against 141 in D's
    run 1, enrichment copies included). The schema turns a call-level parse failure
    into a field-level defect nobody sees.
  - **Stage D design: curly quotes in transit.** `prepare_prompt` sends a copy of each
    chapter with straight double quotes turned into curly ones (`curl_double_quotes`;
    the corpus on disk is unchanged, so its hashes stay valid). Right after the parse,
    `straighten_record_quotes` turns them back in `source_quote` (the only field with
    double quotes on Book 3), so stored records match the corpus. A round-trip test
    keeps the pair in step. Direction is decided by the character before each quote
    (start / whitespace / bracket → opener); on all 96 chapters about 17% face the wrong
    way where paragraphs are glued (cosmetic: JSON doesn't care, and it's undone after
    parsing). Alternating open/close was measured and was worse (40 of 96 chapters have
    an odd count, so it goes out of step).
  - **Stage D result:** 0 of 18 calls unparseable, 0 of 91 records rejected, 0 truncated
    quotes; the chapter 22 reproducer passed both runs; dialogue came through whole.
    Input 137,277 tokens in both runs (+195, +0.14% against C: the cost of the curly
    quotes). Output 7,947 / 7,590.
  - **Truncation guard (added after D, detection only):** a schema truncation stops at
    a speech mark, which in prose follows a comma or colon. A `source_quote` ending in
    `,` or `:` is quarantined as `truncated_quote`. Of 225 distinct quotes (Book 3 +
    all trial runs) only the stage C case ends that way; none of Book 3's 137 (JSON
    mode, can't truncate). Rejected alternatives, measured: "ends like a sentence"
    (rejects good partial quotes); "next character in the chapter is a speech mark"
    (17 of 81 legitimate quotes are, because the model often quotes speech without its
    closing mark).
- **Stage C design:** two flat output models in
  `scripts/pipelines/generate_questions/prompts/response_schemas.py` (`GenStdResponse` for
  EX/FR; `GenMcqResponse` inheriting it and adding `mcq_options: list[str]`):
  `question_type`, `llm_predicted_category`, `llm_predicted_difficulty`, `question`,
  `answer`, `source_reference`, `source_quote`. Plain `str`, no Optionals, defaults or
  validators. Sent as `response_schema` only when a strategy sets `json_response_schema`
  (JSON mode stays the default and the fallback). A drift-guard test checks every output
  field exists on `DraftQuestion`.
  - MCQ field order differs from the prompt (options last)
  - Planned with it, **not yet built:** `DraftQuestion` rejects empty strings (a schema
    guarantees a key's presence, not its content)
- **Decision rule:** adopt C if both runs give 0 unparseable calls, no more rejections
  than A, and the questions read as well on a quick comparison with Book 3's. Otherwise
  fall back to B. Strength of evidence: if C changed nothing (A's ~1-in-6 rate), 0 of 18
  unparseable would happen by chance about 3% of the time (0.83^18); a single 9-call run
  about 19%.
- **Quality read (Dec 17, 2026), same 6 chapters, Book 3 vs D:**
  - Automatic: verbatim quotes EX 75% → 90%, FR 75% → 97%, MCQ 50% → 83%; quotes with
    dialogue up (EX 0% → 17%, MCQ 0% → 27%); quote and answer lengths similar.
  - By hand, 5 per type per setup: quote supports answer Book 3 15/15, D 14/15 (1 FR
    answer not in its quote: the answer names something the quoted lines don't); question
    clear Book 3 13/15 (2 partial), D 15/15; quote complete Book 3 11/15, D 14/15 (every
    partial is quote marks dropped or changed, words exact: 4 vs 1); MCQ distractors 5/5
    in both.
  - No sign of quality loss; quotes more often exact. Notes: the model also curls quotes
    itself in JSON mode; some questions repeat across types (validation's dedup covers it).
- **Decision (Dec 16, 2026; quality read Dec 17):** adopt D (schema + curly quotes in
  transit + truncation guard) for Books 4 and 7. D meets the rule on 18 calls; C alone
  failed it on quality (a silent truncation). Repo record: run review
  follow-up section; module docstring section SOURCE QUOTES lists the seven layers.
- **Later:** with a schema, the SDK fills `response.parsed`, which could replace
  `extract_json_from_response` and the shape check (keep a guard: `parsed` can be None);
  schema enums could enforce category labels; the enrichment passes could get schemas
  too (no enrichment parse failures so far). Record the quote conversion in the run
  manifest (the model sees slightly different text from the corpus file). If
  truncations or parse failures come back at scale: E10 (quote by reference).
- **Status:** concluded (Dec 17, 2026): stage D adopted; quality read done

## E6 — Claim decomposition of reference answers

- **Question:** Does breaking reference answers into claims (units of meaning, each
  checkable on its own) improve how player answers are graded, enough to justify a
  decomposition pass, and if so, how much structure should the claims carry?
- **Why:** tracer finding ([executive summary §1.5](notebooks/01_demos/01_tracer/00_runtime_evaluation_walkthrough.ipynb), *multipart answer ambiguity*): long,
  multi-part answers can't be matched by a single similarity score, so they escalate to
  the LLM judge (the main driver of the ~30% LLM routing share). Claims would let the
  evaluator check each part (SBERT, then NLI, then the LLM), enable partial credit and
  feedback by part, and give the NLI tier its first real viability test.
- **Plan:** `notebooks/02_research/09_claim_decomp/claim_decomposition_plan.md`.
  The main body is a decision grid; Appendix A holds the paper findings (FActScore,
  Dense X, Wanner et al., Hu et al., SemEval-13, QA-SRL) and exploration; Appendix B is
  a draft ADR (feature placement by first consumer), unnumbered until Gate 3 passes.
- **Gates** (each a cheap test that decides whether the next happens):
  0. **Worth solving?** Classify the tracer's wrong and LLM-routed verdicts by cause.
  1. **Does the idea work?** Oracle: grading with hand-made gold claims vs simpler
     rivals (better judge prompt, checklist judge), on real and synthetic adversarial
     player answers.
  2. **Can we produce the claims?** Decomposer arms scored by how much of the oracle's
     gain they keep.
  3. **How much structure?** Plain claims vs type tags vs semantic roles for events.
  4. **Implementation:** decomposition pass on the book run's output; claim-type
     distribution; build.
- **Direction so far (if the gates pass):** a dedicated, re-runnable enrichment pass in
  the content factory (after enrichment, before validation); every question decomposed;
  claims stored alongside `answer_variations`; the pass gates its own output (faithful,
  complete, lint); grounding per claim in validation.
- **Superseded framing:** the original question (generate-as-claims vs a separate pass,
  EX only) gave way to a dedicated pass for all questions; generation changes only if
  Gate 2 shows decomposition needs something from it.
- **Sequencing:** no dependency on generation blocks the book run (plan § 4), so the
  book run goes first with today's prompts and the gates run on its output.
- **Status:** ready: Gate 0 next (book run done Dec 2026; plan drafted Nov 29-30, 2026)

## E7 — Diagnostic agent over the observability layers (incident pre-analysis)

- **Question:** When a pipeline threshold is crossed (e.g. high quarantine rate, a
  whole book failing, circuit breaker tripped, run aborted), can an agent join the
  observability layers and produce a useful pre-analysis for human review — what
  happened, likely causes, suggested fixes — and does it add value over a
  deterministic join alone?
- **Why:** SVE has many observability layers, each answering one question; today the
  human does the cross-layer join by hand (report → call entries → quarantine → logs →
  chapter text). An agent takes over the join and first-pass reasoning, leaving the
  judgement to the human. Grounded in a real, current pain — not agentic for its own
  sake.
- **Mental model:**
  - Position = two separate choices: what it reads (any persisted artifact — the
    file-boundary design makes it a tap, not a pipeline stage) and what its output
    can affect (a report only: no re-runs, no edits, no change to validation results).
  - Evidence layers, read summary-first, drilling down only when the summary can't
    explain the symptom: run receipt / report → call entries → quarantine →
    log file / Prefect logs (last resort — unstructured, expensive) → context
    (manifest, pipeline_config, prompt templates) → source (chapter text, corpus
    record) → written records (for contrast).
  - Agentic because the investigation path depends on what it finds: transport
    failures → retries/timing; unparseable → raw responses; rejections clustered by
    chapter → source text (e.g. corpus defects like run-together words); clustered by
    question type → that strategy's prompt.
- **Hypothesis:** a deterministic incident bundle delivers most of the value; the
  agent adds value on ambiguous, multi-layer failures where the cause isn't visible in
  any single artifact.
- **Arms:**
  1. Incident bundle — deterministic script joins all layers for one run on
     run_id / call_id (each failed call with its quarantine entries, log lines and
     source chapter); human does the analysis (baseline)
  2. Agent over the bundle — reads the joined view, decides what to investigate
     further, writes the pre-analysis
  - Deterministic triage first: known patterns (e.g. transport spike recovered on
    retry) classified by rules; the agent handles what the rules can't explain.
- **Output contract:** every claim cites its evidence (call_id, quarantine record, log
  line); observed facts kept separate from inferred causes; causes and fixes labelled
  as hypotheses with confidence.
- **Metrics:** diagnosis accuracy against injected failures (correct cause named);
  evidence citations valid; human time to root cause (bundle vs agent);
  tokens / cost per diagnosis.
- **Ready-made eval set:** the failure scenarios now in the pipeline test suite
  (generation flow branches, enrichment A–G) inject known failures — did the agent name
  the injected cause?
- **Trigger design:** at run end (or on abort), not mid-run — mid-run evidence is
  incomplete and files are still being written. Needs warnings promoted from log lines
  to structured events in the receipt (e.g. an alerts list: type, scope, value).
- **Prerequisites (existing backlog items that become blockers):** structured alerts
  in the receipt; attempts per call (retries are otherwise only in the logs); llm_pass
  on every log line (lex/semantic share one flow); run_id / call_id single source in
  `process_and_save_response` and job → call naming (the join needs consistent IDs);
  served model per call (once the LLM service fallback applies). Done (Dec 2026):
  circuit-breaker stops in the receipt (`strategy_stops`, with the failure streak) and
  calls needing attention (per-call losses with location and cause).
- **Status:** idea (Nov 14, 2026)

## E8 — Contextual quality auditor (routine sampling for silent issues)

- **Question:** Can a routine observer, sampling a portion of each run, find
  contextual quality problems that record-level checks (Pydantic, semantic
  validation, RAG triad, dedup) miss?
- **Why:** yield measures records passing defined criteria, not whether they are
  contextually sound — e.g. grounded but misrepresents significance, omits a key
  qualification, two valid questions imply conflicting timelines, over-weighting of
  superficial details, coverage gaps.
- **Two possible jobs, depending on what it reads:**
  - *Audit the records* — reads after Silver: clean attribution (anything found is a
    true residual of existing checks); Silver embeddings give a cheap map for
    clustering; can't see rejects
  - *Audit the pipeline* — reads before Silver, rejects included: the only position
    that can detect false rejections (is the ~30% loss deserved?); noisier (rediscovers
    what downstream checks catch); no embeddings / master_id yet
  - Cross-chapter contradictions and coverage gaps only exist at corpus scale
    (accumulated Gold across runs), not per batch
- **Method sketch:** deterministic preselection (embedding clusters, shared
  source_reference, same chapter) picks candidate groups; the agent decides which to
  investigate and retrieves surrounding context. Sample stratified by question type ×
  chapter to match the report groupings. Output is a separate assessment — never
  modifies Silver or the validation result.
- **Output routing:** many findings are generator defects, not record defects
  (superficial emphasis, redundancy) → feed back to generation strategy / prompts
  (prevention upstream over inspection), not just record flags.
- **Metrics:** precision of flagged records; missed contextual errors; false-positive
  rate; cost and latency; compare against a single batch-level LLM judge (may be
  sufficient — a valid outcome).
- **Prerequisites:** hand-reviewed baseline sample (without it, findings can't be
  told apart from noise); Silver with embeddings.
- **Sequencing:** after E7 — E7's inputs already exist and its success is testable
  against injected failures; E8 needs new ground truth.
- **Status:** idea (Nov 14, 2026)

## E9 — Domain-agnostic content factory (a second source corpus)

- **Question:** Can the content factory run on a second, unrelated source corpus with
  changes only at its edges (source selection, certification, prompts, labels), and
  what does it take to make it truly domain-agnostic?
- **Why:** SVE presents Harry Potter as the *reference implementation*. Demonstrating
  a second source would turn "the engine is domain-agnostic" from a claim into
  evidence. Even without the demo,
  the inventory of couplings is useful documentation: what a team would have to change
  to point SVE at their own documents.
- **Observation (Dec 3, 2026, while finishing the generation report work):** the core
  is already generic: chunk the source → call → parse → DTO → quarantine → call
  entries → receipt and report. `source_reference` / `source_quote` are generic
  grounding fields, and lineage (`source_chapter_sha256`) is just `{file name: sha}`.
  The Harry Potter specifics sit at the edges:

  | Edge | What's specific today | Kind of coupling |
  |---|---|---|
  | Source selection | `Book` enum (`BOOK_3 = "prisoner_of_azkaban_"`); file-naming contract `{book}chapter_{NN}.txt` in `get_chapters`; `determine_target_folder` (`nb_cfg.BOOK_TEXT`, and a `THEME` check inside `Book` names) | Structural: the part to generalise |
  | Trust boundary | preflight accepts only a *certified* corpus record | By design: a new source goes through certification, not around it |
  | Prompts | 4 of 5 prompt files mention Harry Potter | Content: prompts should be domain-specific; a new source gets its own set |
  | Labels / text | report title "Harry Potter Trivia"; category labels in prompts and models (e.g. "Character Detail") to check | Cosmetic to moderate |

- **Terminology:** "chapter" and "book" are the Harry Potter names for two generic
  ideas: a *source unit* (the smallest piece of text sent to the model) and a *source
  collection* (a named, certified set of units). "Batch" (units grouped per call) is
  already generic. The `THEME_` members inside `Book` show the strain: themes are not
  books.
- **Hypothesis:** generalising source selection (a source registry / config with a
  per-source naming contract) plus a new prompt set is enough; the call loop, DTO
  chain, quarantine, receipt and report need no change.
- **Method:**
  1. Generalise source selection: `Book` → a source registry or config (collection →
     folder, naming contract, unit-number parsing); themes become their own collection
     type
  2. Pick a public-domain corpus (e.g. Sherlock Holmes from Project Gutenberg); being
     public domain also lifts the redistribution constraint, so it could live in the repo
  3. Certify it through the existing corpus process (qualify → sample → promote)
  4. Write its prompt set; make the report title and category labels configurable
  5. Run the same pipeline on both sources
- **Metrics:** files changed outside the edges (target: none in the call loop, DTO
  chain, receipt or report); the second source's run completes with comparable yield and
  failure profile; time to onboard a source.
- **Possible outcomes:** (a) the full demo; or (b) documentation only: a "changes
  required to be truly domain-agnostic" section in the README or design doc, using the
  coupling table above. (b) is a valid outcome on its own.
- **Prerequisites:** FastAPI + README revamp (the demo would fit the README's
  "what this shows" story).
- **Status:** idea, optional, for later (Dec 3, 2026)

## E10 — Quote by reference: sentence-id citation

- **Question:** Does citing sentence ids, instead of copying quote text, remove quote
  defects (unescaped speech marks, truncation, splicing, paraphrase) without lowering
  question quality?
- **Why:** copying text inside a JSON string is the root of E3's failures. Without a
  schema, speech marks break the JSON; with a schema, the decoder ends the string early
  and the quote is silently truncated. E2 detects splices and paraphrase after the fact
  (33% of Book 3's quotes aren't verbatim even after whitespace normalisation). With
  ids, code builds `source_quote` from the chapter: verbatim by construction. This is
  how RAG citation is usually built: the model cites passage ids, the application shows
  the text.
- **Hypothesis:** quote-related parse failures and truncation go to zero; groundedness
  is 2 by construction for contiguous ids. The remaining error is citing the wrong
  sentences, which the consistency judge (quote ↔ answer) catches.
- **Method:**
  1. At prompt-build time, split the chapter into numbered sentences (`[S1] …`).
     Deterministic splitter; ids stable for a given chapter hash.
  2. The prompt asks for `source_sentences: list[str]` (ids), not `source_quote`.
  3. Code resolves ids → text and fills `source_quote` (the field stays, so enrichment
     and validation are unchanged). Contiguous ids → one quote; non-contiguous →
     flagged as spliced (E2's grade 1).
  4. An unknown id rejects the record at the Bronze gate.
- **Arms:** E3 stage D (curly quotes in transit + schema + truncation guard) vs
  sentence ids, on E3's trial set, each run twice. Lighter arm: **anchors**: the model
  returns only the first and last few words of the passage; code extracts the span
  between them (short strings copy reliably; no sentence splitter).
- **Metrics:** unparseable calls; truncation / structural rejections; groundedness
  grade distribution; consistency judge scores; input tokens (ids add tokens); quality
  read.
- **Costs and risks:** prompt redesign for EX/FR/MCQ; a sentence splitter that handles
  dialogue, abbreviations and the corpus's paragraph joins (U+3000 in 59 of 96
  chapters, no separator at some joins in the rest); larger input; schema and
  `DraftQuestion` changes; new tests.
- **Trigger:** run if quote parse failures or truncations continue after E3's stage D
  (backlog: open decision "Quote by reference").
- **Prerequisites:** E3 concluded (done); splitter checked on the corpus.
- **Links:** E3 (the failures this removes); E2 (grading mostly unneeded for new
  records, still needed for legacy); E1 (alternative to a `find_quote` tool); E5 (a
  numbered chapter placed first is a stable, cacheable prefix).
- **Status:** idea (Dec 16, 2026)

## E11 — Questions per chapter: one chapter per call

- **Question:** If each chapter gets its own 4–6 questions per type (one chapter per
  call), does the quality qualifier still keep thin chapters low, or does the model pad
  them?
- **Why:** the prompts ask for 4–6 questions of a type for "the provided text". With
  two chapters per call that is 4–6 per *call*, half what the strategy planned
  ([`03-0_prompt_eng_strategy.md`](../notebooks/02_research/03_aces_generating_new_questions/03-0_prompt_eng_strategy.md): 4–6 *per chapter*). [Book 3 v2](run_reviews/2026-12-21_book3.md) (`run20261221_7686d4d2`)
  shows the effect: one chapter of a call often takes most of the questions (2–3 against
  11–13 in five calls), chapters 7, 9 and 17 have 2 each, and seven type-and-chapter
  cells are empty. At this rate three books give about 230 EX and 250 FR, at or just
  under the strategy's 250–300 target, before validation.
- **Already settled:** position in the call is not the main cause ([prompt
  experiments](../notebooks/02_research/03_aces_generating_new_questions/03-1_prompt_eng_experimentation.ipynb), iteration v3, primacy check: small position effect, larger content
  effect); v2's skew runs both ways.
- **Hypothesis:** the qualifier holds: thin chapters stay at 0–3 per type, dense ones
  give 4–6, so per chapter adds questions where there is content to ask about.
- **Method:** prompts unchanged; only the batch size changes.
  `--trial --books BOOK_3 --chapters 7 8 9 10 17 18 --batch-size 1` (18 calls). Each
  pair has a thin and a dense chapter in v2.
- **Metrics:** questions per chapter and type against v2; repeated facts within a
  chapter; a quick quality read of the thin chapters' questions.
- **Decision rule:** one chapter per call (for the types where it holds) if the thin
  chapters (7, 9, 17) stay at 3 or fewer per type, with no repeated facts within a
  chapter. Otherwise two chapters per call, and accept the lower count (or add a book).
- **Follow-up if adopted:** Book 3 either re-run in full on the new setup (one setup
  across the three books; ~66 calls) or kept at v2 (fewer questions, mixed setups). Not
  an extra run on top of v2: overlapping runs bring in the deferred overlap and dedup
  questions.
- **Caveat:** per-chapter counts come from `source_reference`, the model's claim
  (`docs/04_pending_design_changes.md` #8, source attribution check).
- **Trial run:** `test20261223_a77f3b46` (18 calls, 88 questions, 0 rejected; two
  `504 DEADLINE_EXCEEDED`, both recovered on retry).
- **Result:**
  - *Counts:* thin chapters went from 0–2 to 4–5 per type (EX 4–5, FR and MCQ 5).
    The count criterion **failed**, but it turned out not to measure padding: the model
    fills its 4–6 per call whatever it is given, so v2's low counts came from competing
    with the other chapter in the call, not from thin content.
  - *Repeats within a type:* none in the thin chapters; one pair in a dense chapter
    (FR, ch 18).
  - *Repeats across types:* 2–5 facts per chapter asked by two or three types, in thin
    and dense chapters alike; about 9–12 distinct facts per chapter remain (v2: 7.4
    questions per chapter). Deduplication in validation removes the rest.
  - *EX answers that go beyond their quote* (blind read, all EX of v2 and the trial,
    one rule): major (main point not in the quote) v2 16/51 (31%), trial 8/28 (29%),
    Fisher p = 1.0. Within the trial: thin chapters 6/14 (43%), dense 2/14 (14%),
    p ≈ 0.21 (indicative). Grader had read the trial's EX earlier, so not fully blind.
  - One trial question copied an EX prompt example from another book (question and
    answer).
- **Decision (Dec 24, 2026):** one chapter per call for Books 4 and 7, all types. It
  restores the strategy's 4–6 per chapter, enforced by structure rather than by the
  prompt, and roughly doubles grounded EX per book (about 26 → 60 at the measured
  rate). Stretching is an EX problem at either batch size: see E12. Decided later
  (Dec 29): Book 3 v3, a full re-run on the final setup. Tried in E13 and not
  adopted: 4–6 *per chapter* in the prompt with two chapters per call (fails the rule at
  both thinking levels).
- **Status:** concluded (Dec 24, 2026): one chapter per call adopted

## E12 — Quote first: response schema field order

- **Question:** If the model writes the source quote before the answer and question,
  do fewer EX answers state things their quote doesn't?
- **Why:** E11's blind read found about 30% of EX answers go beyond their quote on the
  main point. With a response schema the model writes fields in schema order
  (`google-genai` sends the Pydantic field order as `propertyOrdering`), and the order
  was `question → answer → source_reference → source_quote`: the model answered from
  memory, then found a quote to fit.
- **Hypothesis:** quote first, then the answer drawn from it, then the question
  (answer-aware question generation) cuts major stretching substantially.
- **Method:** `GenStdResponse` / `GenMcqResponse` reordered to
  `source_reference, source_quote, answer, question` (MCQ options last); prompts
  unchanged (their output format still lists the old order; the schema decides at
  decoding). Commit `fe697282` on `exp/ex-grounding`. Same chapters as E11, one chapter
  per call: all types once, EX once more.
- **Runs:** `test20261228_93fc87fd` (all types, 84 questions, 0 rejected);
  `test20261228_90fb83c1` (EX only, 28). Baseline: E11's trial `test20261223_a77f3b46`.
- **Decision rule:** adopt if EX major falls to about 15% or less over both runs, with
  no new rejections or loss of count in FR and MCQ.
- **Result:**
  - *EX major:* 8/28 (29%) → 5/54 (9%); Fisher p ≈ 0.05. Run 1 1/26, run 2 4/28.
    Two of the five in thin chapters, three in dense. **Rule met.** Not blind: the
    grader had read both files before grading.
  - *EX minor* (main point grounded, background or a definition added): 11% → 39%.
    Answers now anchor on the quote's main point and embellish around it.
  - *Quotes longer:* median 126 → 174 (run 1) and 214 (run 2) characters; normal max
    435.
  - *One runaway quote:* an FR question in chapter 10 quoted 13,362 characters (a
    whole scene); its answer is not in the quote. Grounding would grade it 2 (real
    text), so validation would not catch it.
  - *One question that doesn't match its answer* (FR, ch 8: the question asks for a
    body part, the answer names the creature): a risk of writing the answer first.
  - FR/MCQ answers found word for word in their quote: unchanged (41/60 → 42/58).
- **Likely cause of the runaway:** the prompts' procedure still puts the quote last
  ("the sentence(s) that serve as the ground truth" for a fact already chosen), so the
  model quotes before any kernel is written (no thinking tokens), and nothing bounds
  the quote's length. Once copying starts, the next word of the chapter is always the
  likeliest token.
- **Next (after round 1):**
  1. *(Done: round 2 below.)* Align the prompts with the schema (EX v0.3, FR v0.5, MCQ v1.3): procedure order
     kernel → quote → answer → question; quote bounded to the 1–3 consecutive sentences
     that state the kernel; output format and examples reordered. Same trial set; compare
     quote lengths, runaways, question–answer mismatches and EX major.
  2. Oversized-quote guard (quarantine above a length limit) whatever step 1 shows: the
     runaway was 1 in 84, so a clean trial can't prove it's fixed.
  3. If runaways persist: a short `trivia_kernel` field first in the schema, so the plan
     is written before the quote.
  4. EX answer-grounding wording (every reason in the quote; skip kernels whose *why*
     isn't stated) as a separate step (EX v0.4), if major stays above target.
- **Gap found:** the run manifest records prompt versions but not the code commit or
  the schema, so this trial and E11's have identical manifests (backlog item).
- **Rule conflict found while choosing examples:** a fact whose name appears pages
  after its description can't meet both "shortest consecutive passage" and "answer in
  the quote". The model can quote the description (answer not grounded), splice (E2
  grade 1) or skip the kernel. Bears on E2's open decision (spliced quotes shown to
  players?) and on E10 (several sentence ids per quote). Decided: marked splices,
  see pending design change #10. Examples show one marked splice; the others avoid it.
- **Interpretation vs answer (for the validation judge):** reading any quote needs
  in-universe context (who "he" is, what a name refers to), and questions must supply
  it to be standalone. The grounding test is whether the quote contains the claim the
  answer makes, not whether outside knowledge was used at all. The tracer judge's
  wording ("anchored in source quote only, no external lore") would also fail the
  interpretive kind: calibrate it, and use one rule for the judge and any EX v0.4
  grounding wording. Test: if the context were wrong, would the answer change? Found
  with an FR example: the question names the character who received something, the
  quote refers to her only by pronoun, and the sender (the answer) is stated. Splicing
  in an earlier passage would not have named her either; it is context, not the claim.
  Backlog: validation judge, grounding wording (pending the aligned-prompt trial).
- **Splice marker:** ` [...] ` confirmed absent from the corpus (2026-12-29), so every
  occurrence in an output came from the model.
- **Round 2: prompts aligned with the schema (Dec 29, 2026)**
  - *Method:* EX v0.3, FR v0.5, MCQ v1.3 (commit `d58c8e54`): goals no longer
    ranked; a ranked priority list (grounded, verbatim and complete, short, good
    question, quantity); procedure in schema order; the quote is the fewest complete
    sentences that state the kernel, up to 3 passages joined with ` [...] ` when it is
    stated in separate places (pending design change #10); new examples (Book 5) in
    schema order, one with a marked splice. Same chapters, one chapter per call, all
    types once.
  - *Run:* `test20261229_0dd3e31c` (87 questions: EX 27, FR 30, MCQ 30; 0 rejected).
    Baseline: round 1's `test20261228_93fc87fd`.
  - *Provenance gap:* the records are stamped `EX_v0.2`, `FR_v0.4`, `MCQ_v1.2`.
    `pipeline_config.py` pointed at the new prompt files but kept the old `prompt_id`
    values. The new files did run: 11 quotes use ` [...] `, which no earlier prompt
    mentions. Fixed in the amended prompts commit; nothing in the pipeline caught the
    drift (backlog: prompt versioning).
  - *Result:*
    - EX major: 1/27 (4%; round 1 9%). Minor: 9/27 (33%; round 1 39%). Not blind.
    - No runaway quote: longest 486 characters, none over 1,000 (round 1 had one of
      13,362).
    - EX quotes longer again: median 277 characters (round 1: 174 and 214).
    - Count held: EX 4–5 per chapter, FR and MCQ 5 each (84 → 87).
    - Splices: 11 of 87 (EX 6, FR 2, MCQ 3), all with the exact marker, 2–3 parts. A
      few include a part the answer doesn't need.
    - FR/MCQ answer found word for word in its quote: 46/60 (round 1 42/58). Of the
      14 misses, 3 are name variants (the quote has a first name only) and are grounded.
      The other 11 are not (MCQ 8, FR 3):
      - *description without the name (6):* the quote describes the thing and the
        answer names it; the model quoted the description instead of splicing in the
        line that names it.
      - *wrong passage (2):* one fact in FR and MCQ quoted from its aftermath; EX found
        the line that names it.
      - *the answer is the speaker (3):* the quote is first person and the question asks
        who. The speaker is the claim here, not context: with a different speaker the
        answer changes (the test above).
    - Two quotes stop mid-sentence (FR, MCQ). The truncation guard only checks for a
      final `,` or `:`.
    - Two EX questions are not Why/How; one MCQ states a character's mistaken belief as
      the fact.
  - *Reading:* the EX target holds with the aligned prompts, runaways are gone and the
    count held. FR/MCQ grounding is the remaining problem: the model rarely splices
    when the name sits apart from the description.
- **Next (after round 2):**
  1. *(Done: round 3 below.)* FR v0.6 / MCQ v1.4: when the answer is a name, the quote must contain it (splice
     in the line that names it); the same for a speaker. Same trial set; compare FR/MCQ
     grounding, splice share and count.
  2. Then a deterministic answer-in-quote check (name variants allowed) that flags
     rather than rejects, run on rounds 2 and 3, to gauge how much the prompt rule
     alone fixes.
  3. Truncation guard: also flag a quote, or a spliced part, that doesn't end as a
     sentence.
  4. Oversized-quote guard still needed: 0 in 87 doesn't prove the fix.
- **Round 3: a name rule for FR and MCQ (Dec 29, 2026)**
  - *Method:* FR v0.6, MCQ v1.4 (commit `30f03b3c`, made after the run from the same files):
    the quote step adds that a name answer must appear in the quote (splice in the line that
    names it) and that a speaker answer must be named in it. EX unchanged (v0.3). Same chapters
    and settings.
  - *Run:* `test20261229_7e815379` (87 questions: EX 28, FR 29, MCQ 30; 0 rejected).
    Versions stamped correctly; a test now checks each `prompt_id` against its file name.
  - *Result:*
    - FR/MCQ answers not grounded (by reading): 9/59 (15%; round 2 11/60). Word for
      word in the quote: 48/59 (round 2 46/60).
    - Splices: 16 (round 2: 11). Two FR cases are now grounded by splicing in the line
      that names the answer; others splice two lines that still don't name it.
    - The same facts fail again: four of round 2's (a charm, a potion, an object, a
      creature's definition), one quoted from its aftermath, and one speaker case.
    - Every failing name appears in its chapter (1 to 23 times), so each kernel could
      have been grounded: the model doesn't follow the rule, rather than being unable to.
    - EX major: 3/28 (11%); rounds 2 and 3 together 4/55 (7%). Two EX questions are not
      Why/How.
    - MCQ answer position: the first option 15/30 (round 2 favoured the second, 14/30).
    - The same passage is cut mid-sentence again, in FR and MCQ.
  - *Reading:* the name rule has a small effect and leaves the same failures, so prompt
    changes have reached a plateau for FR/MCQ grounding. A deterministic check is the
    next lever.
- **Next (after round 3):**
  1. Answer-in-quote check (`scripts/dev/check_answer_in_quote.py`, done): passes if the
     whole answer, or a distinctive word from it (not a generic word such as Professor,
     Potion, Charm or Map), is in the quote. On rounds 2 and 3 it flags exactly the
     records marked by reading (11 and 9); the generic words were chosen on those
     records, so Book 4 is the fair test. It is external evaluation, a run-review step,
     not a data field: grounding's formal check is validation's judge, and a second
     stored answer could disagree with it. When validation is built, run the judge on
     the flagged records; only if it misses them, add the rule as a deterministic tier
     inside validation (it judges support, so not in generation's structural gate).
  2. Shuffle `mcq_options` in code after parsing: the answer's position is skewed in
     both rounds, toward a different option each time.
  3. Later, if flags stay common: extend the quote in code to the nearest sentence that
     names the answer, alongside E2's snapping.
- **Decision (Dec 29, 2026):** adopt the quote-first schema and the aligned prompts (EX
  v0.3, FR v0.6, MCQ v1.4) for Books 4 and 7. EX major stretching: 29% (E11) → 9%
  (round 1) → 4/55, 7% (rounds 2 and 3), under the 15% rule; no runaway quote in 174
  records since alignment; counts per chapter held. FR/MCQ answers not stated in their
  quote level off at about 15% under prompt changes: carried forward as a run-review
  baseline (the check above), not fixed by further prompt rounds.
- **Status:** concluded (Dec 29, 2026): adopted; `exp/ex-grounding` merged into main

## E13 — Two chapters per call with per-chapter prompts

- **Question:** With two chapters per call (the original design, half the calls), do
  prompts that ask for 4–6 questions *per chapter* give each chapter its own quota?
- **Why:** E11 restored the per-chapter quota by structure (one chapter per call,
  about 66 generation calls per book). The original design kept two chapters per call,
  which halves the calls (about 6 minutes and 40k input tokens less per book) and eases
  daily request limits. The risk, recorded before the trial: the model must keep two
  counts in one response, and v2 suggests it doesn't balance chapters on its own.
- **Method:** EX v0.4, FR v0.7, MCQ v1.5 (commit `TWO_PER_CALL_COMMIT`, tag
  `exp/two-per-call-trial`): the quantity line asks for 4–6 *for each chapter*; the
  source-options step says the chapters follow the list's order, separated by
  `--- END OF CHAPTER ---`; splices stay within one chapter. Otherwise the same as
  E12's round 3 (quote-first schema, the same examples). Same chapters, two per call,
  paired as in v2 (7–8, 9–10, 17–18): 9 calls.
- **Decision rule (set before running):** adopt if the thin chapters (7, 9, 17) get
  within 1 of E12 round 3's count per type (one chapter per call, `test20261229_7e815379`),
  there are no new repeats within a type, and EX stretching is not higher. Coverage is
  checked first.
- **Run A, default thinking (`minimal` for Flash-Lite):** `test20261229_35802c90`.
  9 calls, none failed or needing attention; input 151.6k tokens (template 14.4k),
  output 8.6k, thinking 0 (the baseline for run B).
  - *Per call:* 5–6 questions, 47 in all (round 3: 87). The model spread its usual
    total across the two chapters instead of giving each 4–6.
  - *Per chapter, round 3 → run A* (thin chapters 7, 9, 17 in bold):

    | Chapter | EX | FR | MCQ |
    |-|-|-|-|
    | **7** | 5 → 3 | 5 → 4 | 5 → 3 |
    | 8 | 4 → 2 | 5 → 2 | 5 → 2 |
    | **9** | 5 → 2 | 4 → 4 | 5 → 2 |
    | 10 | 5 → 3 | 5 → 2 | 5 → 3 |
    | **17** | 5 → 1 | 5 → 1 | 5 → 2 |
    | 18 | 4 → 4 | 5 → 4 | 5 → 3 |

    Thin chapters: 2 of 9 cells within 1, so **the rule fails on coverage**, and
    stretching and repeats weren't graded. Dense chapters fell too: every chapter got
    about half its one-chapter count.
  - *Compared with v2* (two chapters per call, "the provided text"): the thin chapters'
    totals across types rose from 2 each to 10, 8 and 4. The wording spread the
    questions somewhat; it didn't raise the total.
  - Per-chapter counts use `source_reference`, the model's claim (pending design change
    #8), as in v2 and round 3. With two chapters in a call the claim matters more: by
    reading, one FR question is attributed to chapter 17 though its quote is from 18 (so
    FR 17 may be 0), and one MCQ quote splices a line from each chapter, against the
    same-chapter rule.
  - *Splices:* 12 of 47 (26%; round 3: 16 of 87, 18%).
- **Possible cause:** with `minimal` thinking the model has little room to plan two
  counts before writing. Run B tests this.
- **Run B, `thinking_level: high`:** `test20261229_81fde166`, commit `5a63a813` (the
  strategy's thinking level is passed to the request when set; made during the run from
  the same files). 9 calls, none failed or needing attention; input 151.6k (as run A),
  output 11.6k, thinking 28.7k (so `high` took effect).
  - *Per call:* the split between the two chapters is now even (4–4, 3–3, 5–5; at worst
    2–3), so with room to plan the model can keep two counts. The totals stay short:
    64 questions in all (run A 47; round 3 87).
  - *Per chapter, round 3 → run B* (thin chapters in bold):

    | Chapter | EX | FR | MCQ |
    |-|-|-|-|
    | **7** | 5 → 4 | 5 → 5 | 5 → 4 |
    | 8 | 4 → 4 | 5 → 5 | 5 → 4 |
    | **9** | 5 → 3 | 4 → 4 | 5 → 3 |
    | 10 | 5 → 3 | 5 → 4 | 5 → 3 |
    | **17** | 5 → 2 | 5 → 4 | 5 → 3 |
    | 18 | 4 → 3 | 5 → 4 | 5 → 2 |

    Thin chapters: 5 of 9 cells within 1. FR holds on all three; EX and MCQ fall short
    on chapters 9 and 17 (about 3 per chapter against 4–6 asked). **The rule fails.**
  - *Attribution:* every claimed chapter is one of the call's two; by reading, one FR
    question is credited to chapter 7 though its scene is in 8.
  - *Splices:* 19 of 64 (30%; run A 26%, round 3 18%), rising with two chapters per
    call.
  - *Cost:* thinking adds 28.7k output-billed tokens, about 4.7 times run A's output
    (8.6k); total 191.9k against 160.2k. Run time about the same (3 m 30 s against 3 m
    51 s). The saving from half the calls (template sent half as often) is smaller than
    what thinking adds at the output rate.
- **Decision (Dec 29, 2026):** not adopted. One chapter per call stays for Books 3, 4
  and 7: it gives each chapter its own quota by structure, without thinking tokens. Two
  chapters per call fails the rule at both thinking levels; `high` thinking fixes the
  balance between chapters but not the total for EX and MCQ. FR alone meets the rule,
  but one setup for all types is simpler than a per-type batch size for a saving of
  about 11 calls for Book 3.
- **Learned:** with `minimal` thinking (Flash-Lite's default) the model doesn't keep two
  counts in one response; with `high` it does. Worth knowing for any prompt that asks
  for per-part quotas.
- **Candidate (not planned):** thinking at one chapter per call, for its effect on
  grounding rather than coverage (EX stretching, FR/MCQ answers not in their quote),
  against its token cost. The pipeline now passes a strategy's thinking level when set.
- **Status:** concluded (Dec 29, 2026): not adopted; prompts kept at tag
  `exp/two-per-call-trial`, not merged

## Candidates to move here from the backlog

These were logged as backlog items but are really experiments:

- **E4 — Thinking config:** effect of `ThinkingConfig` on question quality and cost.
   Baseline: all runs so far used the old SDK, which could
  not set thinking, so the model ran at its default — live trials reported
  6_thinking_actual = 0. The 1:1 migration keeps that default (no thinking_config);
  E4 then compares thinking levels against it. Record the thinking setting in the
  manifest / call entries so runs stay comparable.
- **E5 — Caching via chapter-major loop:** chapter-first prompts + chapter-major loop
  so chapter text is cached across question types (ceiling ≈ (k−1)/k of chapter sends
  at ~90% discount; 67% at k = 3). Evidence: repeated identical prompt showed
  3_input_cached_actual = 4037. Revisit when moving off the free tier or for
  full-corpus runs.
  - Arms: (a) implicit caching (free, best-effort; needs an identical prompt
    *prefix*, so chapter text must come first) vs (b) explicit caching
    (`GenerateContentConfig.cached_content` → a cache created via the client;
    guaranteed reuse, but billed for storage per token-hour and needs a minimum
    size; availability on the free tier to verify).
  - Earlier assessment: caching one 2-chapter chunk for three question-type calls
    was judged not worth it — few reuses per cache, short window. Explicit caching
    pays off only with many reuses per cache (e.g. a larger fixed context reused
    across many calls).

---

## Adjacent ideas (outside SVE scope)

General engineering ideas sparked by SVE work. Not SVE work items or experiments: SVE
may serve as a test bed, but nothing here is on the SVE roadmap.

### A1 — Design-drift detection (ADRs, specs, design docs, docstrings vs code)

- **Question:** Can design drift — docs whose claims no longer match the code — be
  caught when it is introduced (per commit / PR), using a decision map, deterministic
  checks, and an LLM reviewing only the relevant diffs?
- **Origin:** SVE corpus work (Nov 23–24, 2026) — stale docstrings found by hand ("the
  review helper", "qualify_corpus marks the corpus certified", "~500 chars"), a spec
  section still "planned" after it was built, a production module importing a test
  fixture, and ADR statuses (P2-020–024) needing rationalisation. Docs treated as
  testable artefacts: the trust-boundary idea applied to the design itself.
- **Mental model:** a **decision map** (like CODEOWNERS, for decisions): each ADR lists
  the modules, specs and design-doc sections it governs, e.g.
  `ADR-P2-026 → scripts/corpus/*, ADR-P2-026_specs.md, design doc "corpus trust
  boundary"`. A diff touching mapped files pulls in exactly the decisions it could
  break, so review is scoped and cheap. Checks of this kind are architecture
  *fitness functions*.
- **Hypothesis:** deterministic checks catch broken references cheaply; the LLM adds
  value on *semantic* drift — every name still exists but the described behaviour
  changed (e.g. a spec says "certified → exit 1" when the code now returns 0).
- **Arms:**
  1. Deterministic (baseline): mapped paths exist; code names cited in docs exist;
     section references resolve; layering rules (e.g. `scripts/` never imports
     `tests/`, via import-linter); every ADR has a status, and Proposed ADRs older
     than N weeks are flagged
  2. Diff-scoped LLM review: for a commit / PR, map changed files → ADRs and docs; the
     LLM gets the diff plus those docs' claims (decomposed into atomic claims) and
     reports each as supported / contradicted / needs a doc update — before merge
  3. Periodic full audit: whole-repo claim check (catches drift that predates the map)
- **Map maintenance** (the map itself can drift):

  | Drift | Example | When | How |
  |---|---|---|---|
  | Coverage — a file no decision covers | a new module in a new folder | at commit | every source file matches a map entry or an explicit "unmapped" list |
  | Dangling entry — the map points at nothing | renamed module, deleted doc section | at commit | every path / glob in the map matches at least one file |
  | Meaning — entry valid but no longer fits | ADR superseded, folder repurposed | periodic | human / LLM review of the map against ADR statuses |

  - Globs (e.g. `scripts/corpus/*`) cover new files in existing areas automatically;
    the coverage check fires only for genuinely new areas — exactly when a decision
    (or an "unmapped" note) should be recorded, by the person adding the file.
  - "Unmapped" is an explicit statement ("considered, no ADR applies"), distinct from
    silently missing.
- **Output contract:** report only (no edits); each finding cites the doc claim and
  the code line; facts kept separate from suggested fixes.
- **Metrics:** precision / recall against a hand-labelled drift set (seed: the SVE
  findings above); time-to-detection (at commit vs found later); tokens per reviewed
  diff.
- **Natural home:** pre-commit hook or CI check.
- **Status:** idea (Nov 24, 2026)
