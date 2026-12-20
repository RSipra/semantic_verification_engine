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
* **08_generated**: JSONL output from the Gemini Generation Pipeline: generation, lex and semantic enrichment, one file per pass per run. Tracked with DVC.
* **09_themes**: Curated collections of text excerpts for cross-book thematic generation (e.g., "Dobby's arc").
* **10_backups**: Saved Docker images, kept for rollback. Currently holds the Phase 1 image (exact-answer matching evaluator).
+* **11_runtime_session_reports_metrics**: Session reports and metrics from the deployed game.


## 📂 Data management

This project follows MLOps best practices by strictly decoupling **Code** (Git) from **Data** (DVC). As a result, the `data/` directory in this repository serves as a skeleton.

* **No copyrighted material:** The source text for the Harry Potter novels is **not included**. To run the generation pipeline, you must provide your own text files in `data/06_books/`.
* **No heavy artifacts:** Large datasets (JSONL), embeddings, and models are tracked via **DVC** (Data Version Control) and stored in a private remote storage bucket.
* **Full observability:** While the raw data is excluded, the run history in `data/07_pipeline_logs/` (manifests, call logs, receipts) is committed. You can audit every run (configuration, token usage, losses and their causes) without needing the data itself.

### 🔄 How to "rehydrate" the project
To get the `generate_question` pipeline running locally:

1.  **Add Source Data:** Place your text files in `data/06_books/` (e.g. `prisoner_of_azkaban_chapter_01.txt`), then certify them with `scripts/corpus/` (generation runs a preflight check against the certified corpus).
2.  **Run the Pipeline:** `python -m scripts.pipelines.generate_questions.run_question_pipeline --books BOOK_3` (add `--trial` to write to `data/trial/`). See the module docstring for the full steps.
3.  **Result:** The `data/08_generated/`is populated by the run, and `data/07_pipeline_logs/` gets its manifest, call logs and receipts. (`05_final/` is produced by the validation pipeline, not yet built.)
