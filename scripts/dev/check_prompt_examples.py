"""
Prompt example check: are the JSON examples in each prompt valid JSON?
----------------------------------------------------------------------
Generation prompts show the model a ---EXAMPLES--- block of the JSON it should return.
Models copy their examples, so a malformed example teaches malformed output: the FR and
MCQ prompts' examples had missing and trailing commas, a missing quote and a wrong key
(run review 2026-12-11, finding 4). This check parses each prompt's examples block.

What it checks:
    - the prompt has a ---EXAMPLES--- ... ---END EXAMPLES--- block
    - the block parses as JSON, after the template's doubled braces ({{ }}, which
      str.format turns into single braces) are turned into single braces
Not checked (yet): whether each example's keys match the LLM output schema.

json.loads stops at the first error, so each failing file reports one error at a time:
fix it, run again.

Usage (from the repo root):
    python scripts/dev/check_prompt_examples.py                  # every *_master_prompt_*.txt
    python scripts/dev/check_prompt_examples.py path/to/prompt.txt ...

Exit codes: 0 all valid · 1 a file is invalid or has no examples block.

Stdlib only.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PROMPTS_DIR = Path("scripts/pipelines/generate_questions/prompts")
PROMPT_GLOB = "*_master_prompt_*.txt"
START_MARKER = "---EXAMPLES---"
END_MARKER = "---END EXAMPLES---"


def extract_examples(text: str) -> tuple[str, int]:
    """
    Return the examples block, with doubled braces made single, and the file line
    number (1-based) of its first line.

    Uses the last START/END marker pair, so a marker mentioned earlier in the
    instructions doesn't count.

    Raises:
        ValueError: a marker is missing, or END comes before START.
    """
    lines = text.splitlines()
    starts = [i for i, line in enumerate(lines) if line.strip() == START_MARKER]
    ends = [i for i, line in enumerate(lines) if line.strip() == END_MARKER]
    if not starts or not ends or ends[-1] < starts[-1]:
        raise ValueError(f"no {START_MARKER} ... {END_MARKER} block")
    start, end = starts[-1], ends[-1]
    block = "\n".join(lines[start + 1:end]).replace("{{", "{").replace("}}", "}")
    return block, start + 2  # line after the START marker, 1-based


def check_text(text: str) -> str | None:
    """None if the examples block is valid JSON, else a message with the file line number."""
    try:
        block, first_line = extract_examples(text)
    except ValueError as e:
        return str(e)
    try:
        json.loads(block)
    except json.JSONDecodeError as e:
        return f"line {first_line + e.lineno - 1}: {e.msg}"
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check that prompt examples are valid JSON.")
    parser.add_argument("paths", nargs="*", type=Path,
                        help=f"prompt files (default: {PROMPTS_DIR}/{PROMPT_GLOB})")
    args = parser.parse_args(argv)

    paths = args.paths or sorted(PROMPTS_DIR.glob(PROMPT_GLOB))
    if not paths:
        print(f"No prompt files found in {PROMPTS_DIR}", file=sys.stderr)
        return 1

    failed = 0
    for path in paths:
        problem = check_text(path.read_text(encoding="utf-8"))
        print(f"{path.name}: {problem or 'valid'}")
        failed += problem is not None
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
