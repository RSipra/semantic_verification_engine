"""
Quote-ending check: does each source quote end where a sentence ends?
--------------------------------------------------------------------
The quote contract asks for complete sentences. A quote, or any part of a spliced
quote (parts joined with " [...] "), is flagged as cut when it doesn't end in
sentence punctuation: . ! ? ... (or the single character) -- or an em dash,
optionally followed by closing marks (curly or straight quotes, a bracket).
Trailing whitespace is ignored. The common case in the E12 trials: the model stops
at a semicolon and drops it.

Suspects are quotes that pass but may still stop mid-sentence: they end on an
abbreviation (Mr. and similar) or on ! or ? plus a closing mark, where the source
sentence may carry on with a speech tag. Checking those needs the source text.

What it can't tell: text that is complete without punctuation (a heading, a sign)
is flagged too. A flag means "read this", not "wrong". All question types are
checked. Output names each record by syn_id only, never its quote.

Usage (from the repo root):
    python scripts/dev/check_quote_endings.py path/to/run_output.jsonl [...]

Exit codes: 0 nothing cut · 1 a quote is cut (suspects alone don't count).

Stdlib only.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

CHECKED_TYPES = ("EX", "FR", "MCQ")
SPLICE = " [...] "
CLOSERS = "\u201d\u2019\"')"                           # ” ’ " ' )
ENDINGS = (".", "!", "?", "\u2026", "--", "\u2014")     # ... ends with "." too
SUSPECT = re.compile(r"(\b(Mr|Mrs|Ms|Dr|Prof|St)\.|[!?][\u201d\u2019\"'])\s*$")


def part_ends_mid_sentence(part: str) -> bool:
    """True if one quote part doesn't end in sentence punctuation (closing marks allowed)."""
    return not part.rstrip().rstrip(CLOSERS).rstrip().endswith(ENDINGS)


def quote_is_cut(quote: object) -> bool:
    """True if any spliced part of the quote ends mid-sentence. Non-strings are not checked."""
    return isinstance(quote, str) and any(part_ends_mid_sentence(p) for p in quote.split(SPLICE))


def is_suspect(quote: object) -> bool:
    """True if the quote ends on an abbreviation, or on ! or ? plus a closing mark."""
    return isinstance(quote, str) and bool(SUSPECT.search(quote))


def classify_records(records: list[dict]) -> tuple[list[dict], list[dict]]:
    """Split records into (cut, suspects), in input order. A cut quote is never also a suspect."""
    cut, suspects = [], []
    for r in records:
        quote = r.get("source_quote")
        if quote_is_cut(quote):
            cut.append(r)
        elif is_suspect(quote):
            suspects.append(r)
    return cut, suspects


def load_records(path: Path) -> list[dict]:
    """One record per non-blank line of a JSONL file."""
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def main(argv: list[str] | None = None) -> int:
    """For each file: cut / checked per question type, then each cut record and each suspect."""
    parser = argparse.ArgumentParser(description="Flag source quotes that stop mid-sentence.")
    parser.add_argument("paths", nargs="+", type=Path, help="run output files (JSONL)")
    args = parser.parse_args(argv)

    any_cut = False
    for path in args.paths:
        records = load_records(path)
        cut, suspects = classify_records(records)
        any_cut = any_cut or bool(cut)

        print(path.name)
        for qtype in CHECKED_TYPES:
            checked = sum(r.get("question_type") == qtype for r in records)
            n_cut = sum(r.get("question_type") == qtype for r in cut)
            print(f"  {qtype}: {n_cut}/{checked} cut")
        for r in cut:
            print(f"  - {r.get('syn_id')} ({r.get('question_type')}): cut")
        for r in suspects:
            print(f"  - {r.get('syn_id')} ({r.get('question_type')}): suspect")

    return 1 if any_cut else 0


if __name__ == "__main__":
    sys.exit(main())
