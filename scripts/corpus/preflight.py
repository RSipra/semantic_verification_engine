"""
Preflight: the per-run check of the corpus trust boundary (ADR-P2-026).

A corpus is certified once (qualify_corpus -> sampling select/show -> promote). Preflight
runs at the start of every generation run and checks that the chapters this run will read
are the certified bytes. Workflow and record fields: ADR-P2-026_specs.md. This module
changes only when that workflow changes.

What it checks, in order (stop at the first failed gate; then collect per-chapter problems):
    1. the corpus record loads and validates
    2. the record is certified
    3. the certification evidence (review CSV, references) is unchanged
    4. each chapter file the run will read is in the record, exists, and matches its
       certified sha256

Scope: only the run's chapters. Corpus-wide changes (adding a book, re-profiling) are
handled by certification, before the trust boundary. Thematic runs are not supported
yet (no certified theme record), so they are refused at step 1.

Plain Python, no Prefect: the generation pipeline wraps run_preflight as a task.
On failure it raises ValueError listing every problem, like the pipeline's other setup
failures; on success it returns what the run records from the certified corpus (run
manifest and question lineage, ADR-P2-027).
"""
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from core.models import CorpusId, Sha256Hex
from scripts.corpus.corpus_models import (ChapterSchema, CorpusSchema, bytes_sha256,
                                          changed_evidence, read_corpus_record, record_path,
                                          load_input)

class PreflightResult(BaseModel):
    """ What a passing run takes from the certified record (run manifest, question lineage)."""
    model_config = ConfigDict(frozen=True, extra="forbid")

    corpus_id: CorpusId
    chapter_sha256: dict[str, Sha256Hex]    # chapter.filename: chapter.sha


def check_evidence(record: CorpusSchema, corpus_root: Path) -> list[str]:
    """Problems for evidence files missing or edited since certification (empty = intact)."""
    return [f"evidence file missing or edited since certification: {rel} "
            "(restore it from git, or re-run certification: sampling select/show/promote)"
            for rel in changed_evidence(corpus_root, record.evidence_files)]


def describe_change(raw: bytes, chapter: ChapterSchema) -> str:
    """How a chapter file differs from its certified record (diagnosis only; the hash decides)."""
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return "no longer valid UTF-8"
    chars, words = len(text), len(text.split())
    if chars == 0:
        how = "emptied"
    elif chars < chapter.character_count:
        how = "shorter: truncated or text removed"
    elif chars > chapter.character_count:
        how = "longer: text added"
    else:
        how = "same length: edited in place"
    return (f"characters {chapter.character_count:,} -> {chars:,}, "
            f"words {chapter.word_count:,} -> {words:,} ({how})")


def run_preflight(target_book_folder:Path, chapter_file_paths: list[Path])-> PreflightResult:
    """ 
    Verify that the chapter files this run will read are the certified corpus bytes.

    Gates 1-4 stop at the first failure (later checks would be meaningless). Chapter
    checks (step 6) collect every problem, so one refusal lists everything to fix.

    Args:
        target_book_folder: the corpus folder the run reads from (holds the corpus
            record). Pass the same folder get_chapters used, never a second path.
        chapter_file_paths: the chapter files this run will read (from get_chapters).

    Returns:
        PreflightResult: the certified corpus_id and {file name: sha256} for the run's
        chapters (for the run manifest and question lineage).

    Raises:
        ValueError: "Preflight refused the run: ..." when the record is missing or
            invalid, not certified, its evidence changed, no chapter files were given,
            or any chapter is not in the record, missing, or changed since certification.
    """

    # 1. load record and chapter files:
    problems: list[str] = []   
    record = load_input("corpus record",
                        target_book_folder,
                        read_corpus_record,
                        problems,
                        hint=" (run qualify_corpus first)",
                        display_path=record_path(target_book_folder))

    if record is None:
        raise ValueError("Preflight refused the run: " + "; ".join(problems))

    # 2. check status:
    if record.status != "certified":
        raise ValueError("Preflight refused the run: "
                         f"corpus {record.corpus_id} is {record.status!r}, not 'certified'.")

    # 3. Has the evidence changed?
    problems += check_evidence(record, target_book_folder)
    if problems:
        raise ValueError("Preflight refused the run: " + "; ".join(problems))

    # 4. are the file paths provided
    if not chapter_file_paths:
        raise ValueError("Preflight refused the run: chapter files not provided.")

    # 5. lookup built once from the record: chapter file name -> certified chapter record
    certified: dict[str, ChapterSchema] = {chapter.filename: chapter
                                          for book in record.content.values()
                                          for chapter in book.chapters.values()}

    # 6. each file this run will read: in the record? same bytes? (collect, don't stop)
    chapter_sha256: dict[str, str] = {}
    for path in chapter_file_paths:
        chapter = certified.get(path.name)
        if chapter is None:
            problems.append(f"{path.name}: not in the certified corpus record")
            continue
        if not path.is_file():
            problems.append(f"{path.name}: file missing")
            continue
        raw = path.read_bytes()
        if bytes_sha256(raw) != chapter.sha256:
            problems.append(f"{path.name}: changed since certification "
                            f"({describe_change(raw, chapter)})")
            continue
        chapter_sha256[path.name] = chapter.sha256

    # 7. any problem -> refuse the run, listing every problem
    if problems:
        raise ValueError(f"Preflight refused the run: {len(problems)} problem(s): "
                         + "; ".join(problems))

    # 8. pass -> what the run needs from the record (manifest now, question lineage)
    return PreflightResult(corpus_id=record.corpus_id, 
                           chapter_sha256=chapter_sha256)
