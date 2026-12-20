# HARRY_POTTER_TRIVIA/notebook_config.py
# ===================================================================
#      CONFIGURATION FOR THE DATA SCIENCE & NOTEBOOK WORKFLOW
# ===================================================================
#
# This file defines the file paths for the data preparation and
# analysis part of the project. It is used by the Jupyter notebooks
# and data scripts.
# ===================================================================

from pathlib import Path
import sys

# Import the function from its nested location within the src package
# This try/except block makes the import robust. It will work
# whether `pip install -e .` has been run or not.
try:
    from src.notebook_support.utils_paths import find_project_root
except ImportError:
    # Fallback if the package isn't installed in editable mode.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from notebook_support.utils_paths import find_project_root

# --- Path Definitions ---
# Find the project root ONCE using utility function.
PROJECT_ROOT = find_project_root()

# Define other paths relative to project root
DATA_DIR = PROJECT_ROOT / "data"
NOTEBOOKS_DIR = PROJECT_ROOT / "notebooks"
SCRIPTS_DIR = PROJECT_ROOT / "scripts"
SRC_DIR = PROJECT_ROOT / "src"
TEST_DIR = PROJECT_ROOT / "tests"

# Data sub-directories
RAW_DATA_DIR = DATA_DIR / "01_raw"
INTERMEDIATE_DATA_DIR = DATA_DIR / "02_intermediate"
MODELS_DIR = DATA_DIR / "03_models"
METRICS_DIR = DATA_DIR / "04_metrics"
FINAL_DATA_DIR = DATA_DIR / "05_final"
BOOK_TEXT = DATA_DIR / "06_books"

# Generated Content
GENERATED_QUESTIONS_DIR = DATA_DIR / "08_generated"
THEMES_DIR = DATA_DIR / "09_themes"

GENERATED_CHECKPOINTS_DIR = GENERATED_QUESTIONS_DIR / "checkpoints"
GENERATED_OUTPUT_DIR = GENERATED_QUESTIONS_DIR / "output"
BRONZE_DIR = GENERATED_QUESTIONS_DIR / "bronze"
SUPERSEDED_DIR = GENERATED_QUESTIONS_DIR / "superseded"

# Prompts Directory
PROMPTS_DIR = SCRIPTS_DIR / "pipelines/generate_questions/prompts"

# Pipeline Reporting & Observability Paths
PIPELINE_LOGS_ROOT = DATA_DIR / "07_pipeline_logs"

MANIFESTS_DIR = PIPELINE_LOGS_ROOT / "manifests"
RUNS_DIR = PIPELINE_LOGS_ROOT / "runs"
LOGS_DIR = PIPELINE_LOGS_ROOT / "logs"

# Offline pipeline trial output tree (for test results segregation from main results)
# Same structure as data/ under a separate root, so throwaway run artifacts can
# be deleted wholesale without touching real run history.
# Outputs only: inputs (books, themes, prompts) are read from the real locations.
TRIAL_DATA_DIR = DATA_DIR / "trial"
TRIAL_PIPELINE_LOGS_ROOT = TRIAL_DATA_DIR / "07_pipeline_logs"
TRIAL_MANIFESTS_DIR = TRIAL_PIPELINE_LOGS_ROOT / "manifests"
TRIAL_RUNS_DIR = TRIAL_PIPELINE_LOGS_ROOT / "runs"
TRIAL_LOGS_DIR = TRIAL_PIPELINE_LOGS_ROOT / "logs"
TRIAL_GENERATED_QUESTIONS_DIR = TRIAL_DATA_DIR / "08_generated"
TRIAL_GENERATED_CHECKPOINTS_DIR = TRIAL_GENERATED_QUESTIONS_DIR / "checkpoints"
TRIAL_GENERATED_OUTPUT_DIR = TRIAL_GENERATED_QUESTIONS_DIR / "output"

# TRACER-specific paths
# LLM runs
TRACER_LLM_GENERATION_DIR = SCRIPTS_DIR / "research/question_generation/tracer_dataset_generation"
TRACER_LLM_GEN_OUTPUTS_DIR = TRACER_LLM_GENERATION_DIR / "llm_outputs"
TRACER_SYNTHETHETIC_LLM_JUDGEMENT_DIR = SCRIPTS_DIR / "research/qa_validation/synthetic"

print("✅ Notebook config loaded.")
