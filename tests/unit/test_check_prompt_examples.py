"""Unit tests for scripts/dev/check_prompt_examples.py (invented prompts in tmp_path)."""

import pytest

from scripts.dev.check_prompt_examples import check_text, extract_examples, main

HEADER = "Instructions mention ---EXAMPLES--- inline, which is not a marker line.\n\n"


def prompt(examples: str) -> str:
    """An invented prompt: header, examples block, a trailing line."""
    return f"{HEADER}---EXAMPLES---\n{examples}\n---END EXAMPLES---\nNow generate.\n"


VALID = '[\n  {{\n    "question": "What colour is the door?",\n    "answer": "Blue"\n  }}\n]'


def test_valid_block_with_doubled_braces_passes():
    assert check_text(prompt(VALID)) is None


def test_extract_makes_braces_single_and_numbers_from_the_file():
    block, first_line = extract_examples(prompt(VALID))
    assert block.startswith("[\n  {\n") and "{{" not in block
    assert first_line == 4      # header 2 lines + marker on line 3 -> block starts on line 4


def test_missing_comma_reported_with_file_line():
    broken = VALID.replace('"What colour is the door?",', '"What colour is the door?"')
    # block line 4 ("answer") is where the parser notices; file line = 4 + 3 = 7
    assert check_text(prompt(broken)) == "line 7: Expecting ',' delimiter"


def test_trailing_comma_reported():
    broken = VALID.replace('"answer": "Blue"', '"answer": "Blue",')
    # the error is reported where the parser notices it: the closing brace, file line 8
    # (the message wording differs between Python versions, so it isn't checked)
    problem = check_text(prompt(broken))
    assert problem is not None
    assert problem.startswith("line 8:")


@pytest.mark.parametrize("text", [
    "no markers at all\n",
    "---EXAMPLES---\n[]\n",                          # no end marker
    "---END EXAMPLES---\n[]\n---EXAMPLES---\n",     # end before start
])
def test_missing_block_reported_not_crashed(text):
    problem = check_text(text)
    assert problem is not None
    assert "no ---EXAMPLES--- ... ---END EXAMPLES--- block" in problem


def test_main_exit_codes(tmp_path, capsys):
    good, bad = tmp_path / "good.txt", tmp_path / "bad.txt"
    good.write_text(prompt(VALID), encoding="utf-8")
    bad.write_text(prompt(VALID.replace("]", "")), encoding="utf-8")

    assert main([str(good)]) == 0
    assert main([str(good), str(bad)]) == 1
    out = capsys.readouterr().out
    assert "good.txt: valid" in out and "bad.txt: line" in out
