# Data Directory

* **01_raw**: Original, immutable data dumps.
* **02_intermediate**: Data in the middle of processing. Contains files such as temporary CSVs, parquets, and cleaning artifacts.
* **03_models**: Saved model weights (e.g., planned fine-tuned SBERT and student model adapters).
* **04_metrics**: Evaluation reports, drift analysis logs, and quality scorecards.
* **05_final**: The "Gold Standard" production database. This is the dataset loaded by the Game Engine.
* **06_books**: The parsed, chapter-segmented Harry Potter corpus (Source of Truth).
* **07_pipeline_logs**: **Traceability Layer.**
    * `manifests/`: "Flight Plans" (JSON configurations saved before a run starts) and per-call logs. Quarantine files (`*_quarantine.jsonl`) stay local: they can quote the book.
    * `runs/`: "Receipts" (JSON summaries saved after a run finishes).
    * `logs/`: Raw console output logs from Prefect (local only).
* **08_generated**: JSONL output from the question pipeline (generation, lexical and semantic passes), one file per pass per run, in `checkpoints/`, `output/`, `bronze/` and `superseded/` (see below). Tracked with DVC.
* **09_themes**: Curated collections of text excerpts for cross-book thematic generation (e.g., "Dobby's arc").
* **10_backups**: Saved Docker images, kept for rollback. Currently holds the Phase 1 image (exact-answer matching evaluator).
* **11_runtime_session_reports_metrics**: Session reports and metrics from the deployed game.


## 📂 Data management

This project follows MLOps best practices by strictly decoupling **Code** (Git) from **Data** (DVC). As a result, the `data/` directory in this repository serves as a skeleton.

* **No copyrighted material:** The source text for the Harry Potter novels is **not included**. To run the generation pipeline, you must provide your own text files in `data/06_books/`.
* **No heavy artifacts:** Large datasets (JSONL), embeddings, and models are tracked via **DVC** (Data Version Control) and stored in a private remote storage bucket.
* **Full observability:** While the raw data is excluded, the run history in `data/07_pipeline_logs/` (manifests, call logs, receipts) is committed. You can audit every run (configuration, token usage, losses and their causes) without needing the data itself.

### 🔄 How to "rehydrate" the project
To get the `generate_question` pipeline running locally:

1.  **Add Source Data:** Place your text files in `data/06_books/` (e.g. `prisoner_of_azkaban_chapter_01.txt`), then certify them with `scripts/corpus/` (generation runs a preflight check against the certified corpus).
2.  **Create the output folders** (DVC does not record empty folders, and a real run stops if one is missing): `mkdir -p data/08_generated/{checkpoints,output,bronze,superseded}`
3.  **Run the Pipeline:** `python -m scripts.pipelines.generate_questions.run_question_pipeline --books BOOK_3` (add `--trial` to write to `data/trial/`). See the module docstring for the full steps.
4.  **Result:** The run's last pass writes to `data/08_generated/output/` and earlier passes to `checkpoints/`; `data/07_pipeline_logs/` gets its manifest, call logs and receipts. After its review, a run is promoted into `bronze/` (below). (`05_final/` is produced by the validation pipeline, not yet built.)

### `08_generated`: from run to Bronze dataset

    08_generated/
        checkpoints/   output of every pass except the last
        output/        output of the last pass: finished, waiting for review
        bronze/        accepted runs and promotions.jsonl: the dataset
        superseded/    runs replaced by a newer run, kept until no longer needed

1. Each pass of a run writes one file: `{run_id}_{pass}_questions.jsonl`.
2. The last pass writes to `output/`; earlier passes write to `checkpoints/`. Checkpoints are never moved.
3. Every run is reviewed (`docs/run_reviews/`) before it is promoted. Trial runs (`test…`) are never promoted; they live in `data/trial/`.
4. Promotion moves a run's output file to `bronze/{run_id}.jsonl` and adds a line to `bronze/promotions.jsonl` (run, books, record count and status, time, reason, review). It is done with `scripts/pipelines/promote_bronze.py`, which refuses trial runs, runs already promoted, failed runs, and files whose record count doesn't match the receipt. A reason and a review are required.
5. `bronze/` holds the current dataset only: validation reads every file in it.
6. A partial re-run (some chapters or question types) is added to Bronze alongside the original run.
7. A full re-run of the same scope replaces the original: the old run moves to `superseded/`, and `promotions.jsonl` records that it was retired and why (a manual step until it is first needed).
8. `superseded/` is a holding area. A run waits there until its successor is promoted and any comparison is done, then it is deleted. DVC history keeps every version: don't run `dvc gc` without `--all-commits`.
9. Duplicate questions are not handled here: validation removes them by meaning (Bronze → Silver).
10. Run records in `07_pipeline_logs/` (manifests, call logs, receipts, quarantine) are never moved or deleted, whatever happens to the run's output: they are the record of every run, and the evidence its review and any supersession rely on.
