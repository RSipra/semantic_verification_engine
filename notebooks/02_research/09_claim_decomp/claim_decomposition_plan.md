# Claim decomposition of reference answers: decision grid
*Experiments doc ref: E6 · Status: parked until after the first book run; Gate 0 runs on its output*

The main body is the decision grid: progressive gates, each a cheap test that decides
whether the next, more expensive one happens. **Appendix A** holds the background (paper
findings) and exploration that produced the options; **Appendix B** is a draft ADR,
unnumbered until a gate makes it a real decision. Source tags such as *[Tracer]* are
explained at the start of Appendix A.

## 1. Decision frame
- **Problem:** long, multi-part answers (mostly EX) can't be matched by a single similarity
  score, so they escalate to the LLM judge. *[Tracer]*
- **Size:** measured at Gate 0, not assumed.
- **Success:** a target margin set at Gate 0 (more correct verdicts, or fewer LLM calls at
  the same accuracy), larger than run-to-run noise.
- **Cheapest decisive test:** the oracle: grading with perfect, hand-made claims.
- **Simplest rivals:** a better judge prompt; an LLM judge given the claims as a checklist.
- **Stop:** any failed gate ends the work; the result is recorded as a finding.

## 2. Gates
| Gate | Question | Evidence (cheapest that answers it) | Pass → | Stop → |
|---|---|---|---|---|
| **0. Worth solving?** | How big is the problem today, and is it multi-part answers? | Tracer results: wrong and LLM-routed verdicts, classified by cause | Errors are real and mostly multi-part | Current evaluator good enough, or a cheaper fix (canonicaliser, judge prompt) targets the real cause |
| **1. Does the idea work?** | Do perfect claims improve grading, and beat simpler rivals? | Oracle: gold claims vs better judge prompt vs checklist judge, on real + synthetic adversarial answers | Claims beat the rivals by the target margin | Adopt the simpler rival; close |
| **2. Can we produce the claims?** | Does a real decomposer keep most of the oracle's gain? | Decomposer arms scored by grading result vs the oracle, plus the rubric | A decomposer gets close enough to the oracle | Try a critique-and-revise prompt, or stop |
| **3. How much structure?** | Do types, roles, and the wh-word rule add value over plain claims? | Plain claims vs type tags vs roles: stability, faithfulness, grading | Structure helps → Appendix B becomes a numbered ADR | Plain claims; Appendix B dropped |
| **4. Implementation** | Pass design, schema, placement, taxonomy | Decomposition of the book run's output; claim-type distribution | Build the pass | n/a |

- **Now:** Gates 0-1 decide whether this is needed; Gates 2+ happen only if they pass.
- **Book run:** goes ahead first, with today's prompts. Nothing the claims need has to come
  from generation (§ 4), so the gates run on the book run's output.
- **Small n:** report counts, analyse changed verdicts one by one, time-box each gate.

## 3. How each gate is tested
**Gate 0: worth solving?** Classify the tracer's wrong and LLM-routed verdicts by cause
(multi-part, alias / naming, judge leniency, unusual phrasing, other). Mostly multi-part →
pass; mostly aliases or leniency → fix those more cheaply first. Set Gate 1's target margin.

**Gate 1: does the idea work?**
- Gold set: my hand decompositions of the sample's reference answers, frozen before use.
- Player answers: tracer answers labelled blind, plus synthetic adversarial answers with
  known labels (paraphrased, partial, wrong, negated, contradictory, verbose, keyword-stuffed).
- Compare: current evaluator · better judge prompt · checklist judge · claim-based tiers
  (SBERT → NLI → LLM). All with gold claims, everything else held fixed.
- Grading must count contradictions and false extras, not only coverage.
- Details: Appendix A.4.

**Gate 2: can we produce the claims?** Decomposer arms (no decomposition, single prompt,
critique-and-revise) scored mainly by how much of the oracle's gain they keep; the rubric
(Appendix A.3) explains why. Answers whether generation needs to change.

**Gate 3: how much structure?** Plain claims vs type tags vs roles for events (Appendix A.2).
Keep a step only if stability and grading improve without faithfulness dropping. Pass →
Appendix B becomes a numbered ADR.

**Gate 4: implementation.** Run the pass on the book run's output, measure the claim-type
distribution, refine the taxonomy, build the pass.

> *Course correction:* the first draft grew method-first from the reading (types, roles, an
> ADR) before asking whether decomposition pays off. It was restructured into gates (value →
> gain → feasibility → structure → implementation) so the cheapest decisive tests come first.

## 4. Dependencies on generation
Checked so the book run isn't blocked by a later change to generation.

| Decomposition needs | Comes from | Needs generation to change? |
|---|---|---|
| Source text to check claims against (grounding) | The chapters, via question lineage (`corpus_id`, `source_chapter_sha256`) rather than `source_quote` | No |
| Relations between claims | Inferred by the decomposer from the answer | No |
| Interrogative word (which role the answer fills) | The question text, deterministically | No |
| Answer type and length | The answer, deterministically | No |

**Conclusion:** no dependency blocks generation. Decomposition, if the gates pass, is a later
pass over existing questions, so the plan is parked until the book run.

---

# Appendix A. Background and exploration

*Source tags: [FActScore], [Dense X], [Wanner], [Hu], [SemEval-13] = papers in Appendix A.1;
[Choi] = Choi et al. 2021, decontextualization (cited by Dense X); [SRL], [QA-SRL],
[Events] = further references at the end of Appendix A.1; [Tracer] = tracer executive summary §1.5
(known limitations); [SVE] = design reasoning in this project.*

## A.1 Background: paper findings
Key references (FActScore, propositions, claim decomposition) and what we take from each.

1. **FActScore:** *Fine-grained Atomic Evaluation of Factual Precision in Long Form Text Generation* (Min et al., EMNLP 2023), https://arxiv.org/abs/2305.14251

- atomic fact = shortest statements that each conveys one piece of information.
- binary label to each fact - bool
- FactScore: "decomposes generations into atomic facts and validates each based on a given knowledge source, leveraging retrieval from the given knowledge source and strong language models"
- in paper generations are biographies - future work to extend to general generations (done since 2022?)
- Factual precision is based on source text
- veriFastScore - newer on Llama 31.8 B with web search
- Performance assess using error rate (diff betweenthe ground truth and the estimated FACTSCORE—as well as whether the estimated FACTSCOREs preserve the ranking between three LMSUBJs)
- Retrieval significantly helps
- even a single sentence consists of multiple pieces of information (e.g., 4.4 per sentence in ChatGPT, 40% of which are a mixture of supported and unsupported information). That’s the quantitative argument for decomposing EX answers
- follow up versions exist e.g. VeriFastScore -> can lead to different outcomes.

FActScore separates decomposition (once, by an LM, close to human) from validation (per fact, by an LM returning True/False probabilities). SVE mirrors it: decompose offline in the pipeline; validate per claim at runtime, using tiers that return confidence scores (SBERT similarity, NLI entailment probability) before an LLM verdict. FActScore measures precision (generated facts vs source); SVE grading measures recall (reference claims covered by the player’s answer), and validation grounding measures precision (reference claims vs chapter).

2. **Dense X Retrieval**: *What Retrieval Granularity Should We Use?* (Chen et al., EMNLP 2024), https://arxiv.org/abs/2312.06648
Dense X defines propositions by three principles: distinct and jointly complete, minimal, self-contained. Its three error types (unsupported, splittable, not self-contained) give SVE’s rubric: faithful, complete, atomic, self-contained. Hand-check on 50 passages: almost all faithful, self-containment the main weakness, so it’s the criterion to watch. Prompt shape: definition + demonstration. Scoring by maximum similarity over units supports per-sentence matching of player answers. SVE extends it with relational claims and essential/supporting roles.

- **Proposition:** an atomic expression of meaning, one distinct factoid, concise and
  self-contained.
- **Three principles:**
  1. Each proposition is a distinct piece of meaning; together they represent the whole text.
  2. Minimal: cannot be split further.
  3. Contextualised and self-contained: includes the context needed to interpret it
     (e.g. coreference resolved; see Choi et al., 2021, decontextualization).
- **Propositionizer:** GPT-4 prompted with the definition + a 1-shot demonstration, then
  distilled into a fine-tuned smaller model.
- **Quality check:** 50 random passages, three error types: not supported by the passage,
  can be split further, not self-contained. Almost all propositions faithful; a small
  share not self-contained.
- **Retrieval evaluation:** a passage scores by the maximum similarity between the query
  and its sentences/propositions; metric Passage Recall@k. Fine-grained units also improve
  downstream QA for a given compute budget.
- **For SVE:**
  - Principles + error types give the rubric: **faithful, complete, atomic,
    self-contained**.

    | Dense X principle / error type | SVE claim | Rubric criterion |
    |---|---|---|
    | Distinct meaning; together they represent the whole text | No claim duplicates another; together they cover the full answer | **Complete** |
    | Minimal: cannot be split further | One piece of meaning per claim | **Atomic** |
    | Contextualised and self-contained (coreference resolved) | Checkable alone: "he" becomes "Harry", "the book" becomes its title | **Self-contained** |
    | Error type: not supported by the passage | Adds or distorts nothing from the reference answer | **Faithful** |

  - Self-containment is the criterion most likely to fail.
  - Prompt shape: definition + demonstration (one or two worked examples).
  - Max-similarity over units supports matching each claim against the player's
    best-matching sentence, not the whole answer.
  - SVE extends it with **relational claims** (because / after) and **essential vs
    supporting** roles, which Dense X doesn't need.
  - Granularity should suit the matching model: SBERT is trained on sentence-length pairs,
    so per-claim matching fits it better than whole-answer matching (expected to shrink
    the ambiguous zone).
  - Possible later use: index chapters as propositions so grounding and attribution checks
    (E2, pending #8) match claims by meaning, avoiding the spliced-quote problem. Cost: an
    LLM pass over the corpus. Validation-pipeline design, not E6.
  - Decomposition loses discourse structure (order, relations); SVE's relational claims
    are what put it back.

3. **A Closer Look at Claim Decomposition** (Wanner et al., *SEM 2024), https://arxiv.org/abs/2403.11903 (also https://aclanthology.org/2024.starsem-1.13/)

**Key idea: the way you split a text into claims changes the result, so measure the
splitting itself.** FActScore scores a text by checking its claims, but the claims come
from FActScore's own splitting step. Split the same text differently and the score
changes, even though the text didn't. Wanner et al. therefore measure decomposition
quality separately, and compare splitting methods.

- **What a good decomposition has:** coverage (nothing in the original left out),
  coherence (every claim faithful to the original), atomicity (each claim as small as it
  can be).
- **DecompScore:** for each original text, count the claims that the original supports
  (judged by an LLM, FActScore-style); average that count over all texts. Higher = more
  faithful pieces per text. A count, not a percentage: a percentage would reward not
  splitting at all (the whole text is trivially "supported" by itself).
  - Blind spots: doesn't show that everything was covered; trivial extra claims raise it.
  - Cheap stand-in: the count agrees closely with an NLI model checking the same thing
    (does the original *entail* each claim?). So an off-the-shelf NLI model is a validated,
    cheap faithfulness check.
- **What counts as atomic:** one property of one thing ("Dobby is a house-elf") or one
  relation between two things ("Lucius owned Dobby"). Events count as things, so an
  event's details become their own small claims: "Harry freed Dobby with a sock" gives
  *Harry did the freeing*, *Dobby was freed*, *the freeing involved a sock*.
  - Comes from Russell (split at *and / because / if*: each part is its own fact) and
    Davidson (treat an event as a thing with participants).
  - Caution: applied fully it splits finer than grading needs; essential vs supporting
    decides what a player must state.
- **Three splitting methods compared:**
  1. **LLM prompt:** the prompt explains the rules above and shows worked examples (they
     re-split FActScore's 21 examples by hand this way); the model returns plain sentences.
  2. **Grammar split (no LLM):** a grammar parser finds the action and who did what to
     whom; each piece is a claim. "Harry tricked Lucius into giving Dobby a sock" →
     *Harry tricked Lucius*, *Lucius gave Dobby a sock*. Same result every time, free, never
     invents; but follows grammar, not meaning: can't turn "he" into "Harry", misses implied
     causes, gives fragments. *(Paper: PredPatt, predicate-argument extraction from a
     dependency parse.)*
  3. **Hybrid:** the LLM splits, guided by the grammar parser's breakdown of the sentence
     and of each worked example. *(Paper: Trankit parser.)*
- **Teach the idea, don't force a schema.** They keep claims as plain sentences rather than
  converting text into fixed slots (actor / action / cause) and back: fixed slots must
  anticipate every shape of meaning, so what doesn't fit is forced or lost.

**For SVE:**
- Measure the decomposer separately from grading (Gate 2), with the NLI count as the
  cheap faithfulness check, plus a coverage check and the gold set for its blind spots.
- Atomicity test for the rubric: one property or one relation per claim.
- Default output: free-text claims in a thin container (a JSON list of `claim` + optional
  `tag`); rules and examples in the prompt; role slots only if Gate 3 shows a clear gain.
- The grammar split is a possible free baseline arm at Gate 2 (check how it did in the
  paper first).
- Splitting variation is frozen in SVE: claims are made once and stored, so every player
  is graded against the same claims.

### Further references (event structure and semantic roles)
 
(add notes when read)

- **[Hu]** Hu, Long & Wang (2024), *Decomposition Dilemmas: Does Claim Decomposition Boost or Burden Fact-Checking Performance?*, https://arxiv.org/abs/2411.02400
  - Read for: when splitting hurts, and why a no-split baseline is needed.
- **[SemEval-13]** Dzikovska et al. (2013), *SemEval-2013 Task 7: The Joint Student Response Analysis and 8th Recognizing Textual Entailment Challenge*, https://aclanthology.org/S13-2045/
  - Read for: the label set for grading student answers (correct, partially correct,
    contradictory, ...).
- **[QA-SRL]** He, Lewis & Zettlemoyer (2015), *Question-Answer Driven Semantic Role Labeling*,: each role expressed as a wh-question about the event. Closest to SVE: a quiz question is a wh-question about one role. Known limit: easy to get answerable questions, hard to ensure every question is covered (completeness) https://aclanthology.org/D15-1076/
  - Read for: abstract and Figure 1 only; roles written as who / what / why questions.
- **[SRL]** Gildea & Jurafsky (2002), *Automatic Labeling of Semantic Roles*, Computational: the foundational semantic role labelling paper (roles such as agent and patient around an event) Linguistics, https://aclanthology.org/J02-3001/
  - Optional: where semantic roles in NLP started.
- **[Events]** Maienborn (2011), an action is an event; each detail is a separate statement about it. Readable entry point: *Event semantics* (handbook chapter), https://ub01.uni-tuebingen.de/xmlui/bitstream/handle/10900/47121/pdf/Maienborn_2011_Event_semantics.pdf
  - Optional: §2-3; events treated as things, and why states are different.
- **[Choi]** Choi et al. (2021), *Decontextualization: Making Sentences Stand-Alone* (search by title; link not verified)
  - Optional: what "self-contained" requires.
- **[ANLI]** Nie et al. (2020), *Adversarial NLI: A New Benchmark for Natural Language Understanding* (search by title; link not verified)
  - Optional: the "strong NLI model" behind the DecompScore proxy.

## A.2 Claim definition
- A claim is a **unit of meaning that can be checked on its own**, not a sentence: one
  sentence can hold several claims. *[FActScore] atomic facts; [Dense X] propositions*
- **Atomic claim:** one fact (who / what / where). *[FActScore], [Dense X] (minimal)*
- **Relational claim:** how facts connect (because, after, in order to). The relation is a
  claim in itself: a player who states both facts but not the link has missed the point.
  *[Wanner] (neo-Davidsonian: events and relations as separate claims); [SVE] for grading*
- **Role:** essential (what the question asks) vs supporting (detail). *[Tracer] ("core
  claims"); [SemEval-13] (grading against parts of a reference answer)*
- Edge-case rules to settle: pronouns and references *[Dense X], [Choi]*, lists, when a
  detail earns its own claim *[Wanner] (granularity)*.
- **Claim type** (working list, derived from the gold set and refined on the book run, not
  fixed in advance): event, state / attribute, definition, relation / explanation,
  list / membership, quantity / date, **other**. Not every answer is an event: definitions,
  states and explanations are common. *[Events] (states as a separate category); [SVE]*
- **Type-specific structure:**
  - **event → roles:** actor, action, object, location, time, means, cause. *[SRL],
    [QA-SRL], [Events]; via [Wanner] (neo-Davidsonian)*
  - **definition** → category + distinguishing feature; **relation** → its parts + the link;
    **list** → members; **quantity / date** → value. *[SVE]*
  - **other → generalised claim:** free text, no structure. The fallback that keeps the
    scheme flexible; a high share of `other` means the taxonomy doesn't fit. *[SVE]*
- **Essential role from the question:** the question's wh-word points to the role or type it
  asks about (why → cause, how → means, who → actor, where / when → location / time).
  Checked against my judgement in the gold set. *[QA-SRL]; [SVE]*
- Worked examples (2-3 tracer EX answers, decomposed by hand)

## A.3 Rubric (claim quality)
Atomic / self-contained / faithful / complete: how each is judged.

- **Objectivity:** decomposition cannot be made unique (granularity is a convention), but
  each criterion can be made checkable: *[Wanner] (sensitivity to decomposition)*
  - **Faithful:** the reference answer entails each claim (NLI). *[Wanner] (DecompScore);
    [Dense X] (error type: not supported)*
  - **Complete:** the claims together entail the reference answer (round trip). *[Dense X]
    (propositions jointly represent the whole text)*
  - **Atomic / self-contained:** lint rules (e.g. two clauses joined by "and"; a claim
    starting with a pronoun). Heuristics that flag, not proofs. *[Dense X] (error types:
    splittable, not self-contained); [SVE] (heuristics)*
  - **Stability:** agreement across repeated runs of the same decomposer. *[SVE]*
- **Systematic consistency:** one definition, applied the same way to every answer (fixed
  prompt version, worked examples including edge cases, temperature 0). *[Dense X] (definition
  + demonstration); [SVE]*

## A.4 Method details

### Gate 1 (oracle vs rivals)
**Gold set (hand decompositions):** the standard the LLM decompositions are compared against.
*[FActScore] (human-annotated facts as ground truth); [Dense X] (hand check of 50 passages)*
- Write the definition and edge-case rules (Appendix A.2) first, then decompose the sample by hand.
- Run the instruments (Appendix A.3) and an LLM rule-check on the gold set. The LLM **flags only**; I
  decide. An LLM that rewrites the gold set would make it look like LLM output and inflate
  the arms' agreement (circularity). *[SVE]*
- A flag I disagree with points to an unclear rule: refine the definition. *[SVE]*
- **Freeze the gold set before running the arms.**
- Optional: re-decompose 3-4 answers days later; my self-agreement is the realistic ceiling.
  *[SVE] (annotator agreement as the ceiling)*

- **Sample:** the gold-set questions (chosen because they have tracer player answers).
  Size is set by the number of player answers per question. *[SVE]*
- **Labels:** each player answer labelled right / wrong (/ partial) by me, **blind**: before
  seeing the claim-based results, and independent of both evaluators. *[SemEval-13]
  (labelled student responses); [SVE] (blind)*
- **Baseline consistency with the tracer:** evaluator logic, SBERT model and thresholds are
  unchanged since the tracer (the SDK migration and package updates were infrastructure:
  DTOs, client); SBERT scores have been stable; the LLM judge uses the same model (Gemini
  3.1 Flash-Lite). The judge still varies run to run, so: temperature 0, baseline run 2-3
  times, averaged; the run-to-run spread is the noise floor a before/after delta must beat.
  *[SVE]*
- **Hold everything else fixed:** same answers, SBERT model and thresholds, judge prompt and
  model. Only the claim-based path changes. *[SVE]*
- **Two claim sources:** gold claims (does claim-based *evaluation* work?) then LLM claims
  (does it still work with the decomposition we'd ship?). Gold helps but LLM doesn't means
  the decomposer is the problem. *[Wanner] (separating decomposition error from evaluation)*
- **Record per answer:** verdict, resolving tier, scores, latency (accuracy shows whether
  claims helped; tiers show how). *[SVE]*
- **Comparison arm (optional):** the tracer's proposal, an LLM judge scoring against the
  claim checklist (fixes leniency) vs per-claim SBERT → NLI → LLM (fixes cost and latency).
  *[Tracer] (checklist judge, NLI after decomposition); [SemEval-13] (grading as entailment);
  [FActScore] (per-fact validation with a confidence)*
- Matching detail: compare each claim with the player's best-matching sentence, not the
  whole answer. *[Dense X] (max similarity over units)*

- **Rivals, not only claim-based variants:** current evaluator (baseline), better judge
  prompt (few-shot, near-misses), checklist judge (gold claims given to the LLM), claim-based
  tiers (SBERT → NLI → LLM per claim). NLI must beat the simpler rivals to earn its place.
  *[Tracer]; [SVE]*
- **Adversarial synthetic player answers** alongside the real ones: correct (paraphrased),
  partially correct (essential claims missing), plausible but wrong, negated, contradictory,
  verbose "say everything" answers, keyword stuffing. Labels known by construction, so cheap
  to produce in quantity; real answers remain the realism check. *[SVE]*
- **Player-side precision is a core requirement:** coverage alone rewards "say everything"
  answers and misses negation. Contradictions (NLI) and false extra claims must count.
  *[SemEval-13] (contradictory label); [SVE]*
- Considered alternative: decomposing player answers too (claim-to-claim matching). Costlier
  at runtime; noted, not tested first. *[SVE]*

### Gate 2 (decomposer arms and instruments)
**Arms (ways to decompose)**, all measured with the same instruments:
- A0: no decomposition (whole answer as one claim), the baseline. *[Hu] (decomposition can
  hurt)*
- A1: single prompt, definition + worked examples (variants, e.g. FActScore-style vs
  Wanner-style examples). *[FActScore], [Wanner], [Dense X] (prompt shape)*
  - **Constraint added step by step:** A1a generalised claims → A1b + type tag → A1c + roles
    for events (only if A1b shows typing helps). "Bound enough" = higher stability without
    lower faithfulness. *[SVE]*
  - Structure carried by examples more than rules; every type has the `other` escape
    hatch; deterministic steps (numbers, dates, lists, wh-word → essential role) done in
    code, not by the model. *[Dense X] (definition + demonstration); [SVE]*
- A2: decompose, critique, revise. Only if A1 falls short. *[SVE]*
- Fine-tuned decomposer: out of scope (needs hundreds of gold decompositions). *[Dense X]
  (Propositionizer)*

**Instruments (ways to measure):** gold agreement, faithful, complete, lint, stability, tokens
per answer. Written as clean functions: they can move into the real pass as its checks.
*[Wanner] (measure the decomposer separately from what it feeds); [SVE]*
- Score each arm mainly by how much of the oracle's grading gain it keeps; the rubric
  explains why. *[Wanner] (separating decomposition error from evaluation); [SVE]*
- Answers the book-run question: does generation need to change (e.g. quotes covering every
  claim, relations stated explicitly)?

### Gate 4 (book run)
- Run the decomposition pass (chosen arm) on the book run's output: hundreds of questions,
  representative of the bounded scope (these books, question types and prompts).
- Measure the claim-type distribution per question type and the share of `other`; refine
  the taxonomy. The pass is re-runnable, so refinement is cheap. *[SVE]*
- Pass design, schema field, placement in the content factory; the numbered ADR is written
  when the pass is built.

## A.5 Working direction
*Ideas from exploration, confirmed or revised by the gates.*
- Decomposition is a **dedicated enrichment pass**, re-runnable with its own prompt version,
  so the claim definition can change without regenerating questions. It also covers legacy
  questions. *[SVE]*
- **Every question** is decomposed; a short answer yields one claim (one shape, one
  evaluator path). *[SVE]*
- Claims are a **reference field alongside `answer_variations`**: the evaluator tries exact
  and fuzzy matching against the answer and its variations first, then claim coverage. *[SVE]*
- Verification of claims (three checks on the same claims): *[SVE]*

  | Check | Compares | Question | Where |
  |---|---|---|---|
  | Decomposition quality | claims ↔ reference answer | Captured the answer correctly? | Decomposition pass (output gate) |
  | Grounding | claims ↔ source chapter | True according to the source? | Validation pipeline |
  | Grading | claims ↔ player answer | Did the player cover them? | Evaluator (runtime) |

- Design notes (Dec 2026), for Gate 4 if it is reached: *[SVE]*
  - **Enrichment, not repair.** The pass adds claims and never overwrites the reference
    answer. If it finds a bad answer it records a reason code and the record goes back;
    it does not fix it. Reason codes: `reshaped` (correct but badly shaped answer),
    `quarantined` (incomplete or wrong), `question_flagged` (ambiguous question, several
    valid answer sets).
  - **The decomposition-quality check builds on the RAG triad.** It runs only when the triad
    passes, so the answer is already trusted and the main thing to prove is claims ≡ answer
    (nothing added, nothing dropped). Failure attribution: triad fails → generation;
    only this check fails → the claims are rejected, not the question.
  - **Cheap checks first, but as tripwires, not validators:** count against a number stated
    in the question ("name the three…"), an atomicity heuristic (false positives on names
    like "Fred and George"), each claim matched to the source passage; the LLM equivalence
    check is the real validator. On the book run, keep a deterministic check only if it
    fires and agrees with the LLM verdict.
  - Legacy questions have no `source_quote`, so claim-to-source matching applies to
    synthetic questions only.
  - **Generation prompt:** no vague "answers should be decomposable" instruction, and no
    prompt change mid book run. If decomposition moves into generation later, it becomes a
    schema field with a definition and examples, decided from the reason-code counts.
  - Whether claims are required or optional in Silver is an ADR candidate: required costs
    yield on multipart questions; optional means two matching paths at runtime.

## A.6 Downstream consequences
Partial-credit scoring; evaluator routing change; schema field for claims.

- **Partial credit:** fraction of essential claims covered, scaled to the question's points,
  so every question keeps the same maximum (+1 per claim would make long answers worth
  more). Open: weighting, the "correct" threshold for binary game logic (the tracer proposed
  e.g. 3/4 core claims), contradiction vs omission, feedback on what was missed. Needs
  per-claim labels to test. Game-design decision: design doc / ADR once tested.
  *[Tracer] (core-claim threshold); [SemEval-13] (partially correct and contradictory labels);
  [SVE] (consistent maximum)*
- **Schema:** a claims field. `semantic_lore_concepts` are topic tags, not claims (a tag
  can't be true or false); decide whether it evolves into claims or claims get their own
  field. *[Tracer] (proposed evolving `semantic_lore_concepts`); [SVE] (tags vs claims)*
- **Precision and recall from one decomposition:** grading = recall (reference claims
  covered by the player's answer); grounding in validation = precision (reference claims
  supported by the chapter). *[FActScore] (precision against a knowledge source); [SVE]*
- **Entity canonicalisation** (aliases via `semantic_entity_refs`) improves per-claim SBERT
  matching; include it at Gate 1 or record that it's missing. *[Tracer]*
- **Stored claims** freeze decomposition variation: every player is graded against the same
  claims, and the validation pipeline can inspect them before use. *[Wanner] (sensitivity);
  [SVE]*
- Later: chapters as propositions for meaning-based grounding and attribution (E2, pending #8).
  *[Dense X]*

- **Role- and type-specific matchers:** deterministic for list, quantity and date; semantic
  for definitions and explanations. Feedback by role ("you got *who*, not *why*"). *[SVE]*
- Known claim-type distribution can feed back into the generation prompt (answers phrased in
  forms that decompose and match well). *[SVE]*

## A.7 Architecture implications
How the exploration surfaced a possible core design change. Recorded as a draft in
Appendix B; it becomes a decision only if Gate 3 passes.

### How we got here
1. **Decomposition as a pass.** Claims come from a dedicated enrichment pass, so the
   definition can change without regenerating questions (Appendix A.5). *[SVE]*
2. **Claims must be validated.** Claims are LLM output that grading relies on, so the pass
   sits in the content factory, after enrichment and before validation. Validation gains
   from them too: grounding per claim instead of matching a spliced `source_quote` (E2,
   pending design change #8). *[SVE]*
3. **Structured claims need descriptive features; plain decomposition doesn't.** Splitting
   into plain claims needs nothing extra. Structuring them does: claim types with
   type-specific matchers, semantic roles for events, and the interrogative word →
   essential role rule (Appendix A.2) depend on answer type, answer length and the question's
   interrogative word. *[SRL], [QA-SRL], [Events]; [SVE]*
4. **Those features are planned for the context refinery,** which runs after validation
   (ADR-P2-003: all features in one offline feature store). The pass needs them earlier.
5. **Resolution:** a feature belongs where its first consumer is. Content-supporting
   features move to the content factory; runtime-only features stay in the refinery.
   Options considered and rationale: Appendix B. *[SVE]*

---

# Appendix B. Draft ADR: Content-supporting features computed in the content factory (Feature placement by first consumer)

**Status:** Draft (unnumbered; becomes a numbered ADR if Gate 3 passes and the pass is built) <br>
**Phase:** 2


### Decision

Descriptive features that **content production depends on** are computed in the **content
factory**, stored in Silver and read downstream. Features that **only shape runtime
behaviour** stay in the **context refinery**. Boundary rule:

> **A feature belongs where its first consumer is.**

This refines the boundary set by ADR-P2-003 (Context Refinery Pattern), which moved all
descriptive feature generation into the context refinery as an offline feature store.

**Trigger.** Claim decomposition (experiment plan: *Claim decomposition of reference
answers*) is planned as a content factory pass after enrichment and before validation,
because claims are LLM output that grading relies on and must pass the validation gate.

Splitting an answer into plain claims needs no descriptive features. The dependency comes
from **structuring** the claims, which the experiment tests as successive arms:
- **Claim types** (event, state / attribute, definition, relation / explanation,
  list / membership, quantity / date, other), each with a structure suited to it and a
  matcher suited to it: deterministic for quantities, dates and lists; semantic for
  definitions and explanations.
- **Semantic roles for event claims** (actor, action, object, location, time, means,
  cause), following semantic role labelling (Gildea & Jurafsky, 2002) and neo-Davidsonian
  event semantics (Davidson, 1967; applied to decomposition by Wanner et al., 2024).
- **Essential role from the question:** QA-SRL (He et al., 2015) expresses each role as a
  wh-question, and a quiz question is a wh-question about one role, so the interrogative
  word points to the essential claim (*why* → cause, *who* → actor).

These need three descriptive features currently planned for the refinery: **answer type**
(quantity / date claims and their matchers), **answer length** (single- vs multi-claim
answers), and the question's **interrogative word** (essential role). The decomposition
pass needs them before the refinery runs.

| Feature | First consumer | Placement |
|---|---|---|
| Answer type (text / numeric / date / year) | Claim decomposition | Content factory |
| Answer length | Claim decomposition | Content factory |
| Interrogative word | Claim decomposition | Content factory |
| Difficulty calibration, filtering categories, gameplay-derived features | Runtime | Context refinery |

The moved features are deterministic (code, not an LLM), so passing through the content
factory means schema gating and lineage in Silver, not an LLM check.


### Options considered
1. **Decompose after the context refinery.** Decomposition reads the features where they
   are computed today.
2. **Compute the features twice.** The decomposition pass and the refinery call the same
   shared functions; each stores its own result.
3. **Move content-supporting features into the content factory.** Computed once, stored in
   Silver, read downstream (including by the refinery).

### Selected option
Option 3 (move content-supporting features into the content factory)

### Rationale

- **Option 1 breaks a core invariant.** Either refinery output feeds back into the content
  factory (violating unidirectional flow: content factory → context refinery → runtime), or
  claims are produced in the refinery and reach Gold without passing validation. Claims are
  what grading relies on, so they must pass the validation gate.
- **Option 2 duplicates data.** Shared code keeps one definition, but two computations and
  two stored copies can drift, and it is unclear which copy is authoritative.
- **Option 3 computes once, in the right place.** Content production consumes these
  features first, so they belong where it runs. The refinery reads them from upstream
  instead of computing them.
- **The rule generalises.** "First consumer" decides placement for future features without
  revisiting the subsystem boundary each time.


### Trade-offs
**Pros:**
- One computation and one stored copy per feature: no drift.
- The features gain Silver lineage and schema gating, like the rest of the content.
- Unidirectional flow is preserved.
- Claims can use the features in production, and validation can use the claims (per-claim
  grounding).

**Cons:**
- The context refinery is no longer the single home of all features; the feature set is
  split across two subsystems by a rule rather than by subsystem.
- Silver schema change (new fields), plus a migration of where the feature code lives.
- Differs from the tracer design, so the tracer remains a snapshot of the earlier boundary
  (ADR-P2-025).


### Risks

- **Rule drift.** Features may be placed by habit rather than by first consumer. Mitigation:
  state the rule in the design doc's feature section and check new features against it.
- **Premature change.** The move is justified only if the experiment adopts **structured**
  claims (type tags, roles, essential role from the interrogative word). If plain claims
  are chosen, the dependency weakens or disappears. Mitigation: it stays a draft until
  Gate 3 reports; meanwhile the experiment notebook computes the features inline.


### Consequences & Future considerations

- **On acceptance:** amend ADR-P2-003's summary in the ADR index; update the design doc
  (subsystem diagram, data lifecycle, feature ownership); add the fields to the Silver
  schema (Optional first, per the schema-evolution rule); move the feature functions; the
  refinery reads them instead of computing them.
- **If a gate stops decomposition, or Gate 3 chooses plain claims:** drop the draft; the refinery keeps all descriptive features (ADR-P2-003
  unchanged).
- Related: pending design change #8 (source attribution check; per-claim grounding).
- Future: other content factory passes that need descriptive features follow the same rule.
