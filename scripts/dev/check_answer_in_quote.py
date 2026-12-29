"""
Answer-in-quote check: does each FR and MCQ answer appear in its source quote?
-------------------------------------------------------------------------------
A fact answer is grounded only if its quote states it, and for a name or a thing that
usually means the quote contains its name. The common failure is a quote that describes
the thing without naming it, or a first-person quote ("made by me") when the answer is
the speaker. This check finds those, for run reviews.

How an answer passes (both texts normalised: lower case, straight quotes, spaces
collapsed):
    1. the whole answer, without a leading article, is in the quote; or
    2. any distinctive word of the answer is in the quote as a whole word. Distinctive
       words are the answer's words minus GENERIC_WORDS, with a trailing 's dropped, so
       "Peter Pettigrew" passes on "Pettigrew" but "Wolfsbane Potion" needs "Wolfsbane".

What it can't tell: whether the quote supports the claim around the word (a quote can
name the answer and still not state it), and anything about EX answers, which are
explanations. A flag means "read this", not "wrong". In the pipeline this rule belongs
in validation, as a deterministic tier before the LLM judge.

Output names each flagged record by syn_id and answer only, never its quote.

Usage (from the repo root):
    python scripts/dev/check_answer_in_quote.py path/to/run_output.jsonl [...]

Exit codes: 0 nothing flagged · 1 a record is flagged.

Stdlib only.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

CHECKED_TYPES = ("FR", "MCQ")

# Words that can't show on their own which answer the quote means: articles and small
# words, titles, kinds of magic, "map", number words, "year". The distinctive part of a
# name like "Fidelius Charm" or "The Marauder's Map" is the other word. When unsure, put
# a word here: a longer list costs extra reading, a shorter one hides failures.
GENERIC_WORDS = frozenset({
    "the", "a", "an", "of", "and", "in", "on", "to", "for", "with", "by", "at",
    "professor", "mr", "mrs", "miss", "sir", "madam", "lord",
    "potion", "charm", "spell", "curse", "jinx", "map",
    "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
    "year", "years",
})


def normalise(text: str) -> str:
    """Lower case, curly quotes and apostrophes made straight, whitespace collapsed."""
    text = text.lower()
    for curly, straight in (("\u2018", "'"), ("\u2019", "'"), ("\u201c", '"'), ("\u201d", '"')):
        text = text.replace(curly, straight)
    return re.sub(r"\s+", " ", text).strip()


def distinctive_words(answer: str) -> list[str]:
    """The answer's words, in order, with a trailing 's dropped and GENERIC_WORDS removed."""
    words = re.findall(r"[a-z0-9][a-z0-9'-]*", normalise(answer))
    words = [re.sub(r"'s$", "", w) for w in words]
    return [w for w in words if w and w not in GENERIC_WORDS]


def answer_in_quote(answer: str, quote: str) -> bool:
    """True if the whole answer (no leading article) or a distinctive word of it is in the quote."""
    whole = re.sub(r"^(the|a|an) ", "", normalise(answer))
    q = normalise(quote)
    if whole and whole in q:
        return True
    return any(re.search(rf"\b{re.escape(w)}\b", q) for w in distinctive_words(answer))


def flag_records(records: list[dict]) -> list[dict]:
    """
    FR and MCQ records whose answer is not in their quote, in input order, each as
    {"syn_id", "question_type", "answer"}. Other question types are skipped.
    """
    return [
        {"syn_id": r.get("syn_id"), "question_type": r["question_type"], "answer": r["answer"]}
        for r in records
        if r.get("question_type") in CHECKED_TYPES and not answer_in_quote(r["answer"], r["source_quote"])
    ]


def load_records(path: Path) -> list[dict]:
    """One record per non-blank line of a JSONL file."""
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def main(argv: list[str] | None = None) -> int:
    """For each file: flagged / checked per question type, then each flagged record."""
    parser = argparse.ArgumentParser(description="Flag FR/MCQ answers not found in their quote.")
    parser.add_argument("paths", nargs="+", type=Path, help="run output files (JSONL)")
    args = parser.parse_args(argv)

    any_flagged = False
    for path in args.paths:
        records = load_records(path)
        flagged = flag_records(records)
        any_flagged = any_flagged or bool(flagged)

        print(path.name)
        for qtype in CHECKED_TYPES:
            checked = sum(r.get("question_type") == qtype for r in records)
            n_flagged = sum(r["question_type"] == qtype for r in flagged)
            print(f"  {qtype}: {n_flagged}/{checked} flagged")
        for r in flagged:
            print(f"  - {r['syn_id']} ({r['question_type']}): {r['answer']}")

    return 1 if any_flagged else 0


if __name__ == "__main__":
    sys.exit(main())
