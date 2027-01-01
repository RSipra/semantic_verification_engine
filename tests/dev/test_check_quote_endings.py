"""Unit tests for scripts/dev/check_quote_endings.py (invented quotes; files in tmp_path)."""

import json

import pytest

from scripts.dev.check_quote_endings import (classify_records, is_suspect, load_records, main,
                                             part_ends_mid_sentence, quote_is_cut)


# --- part_ends_mid_sentence ------------------------------------------------------------
@pytest.mark.parametrize("part", [
    "Invented sentence.",
    "Invented shout!",
    "Invented question?",
    "Invented trailing off...",
    "Invented trailing off\u2026",
    "Invented interruption --",
    "Invented interruption\u2014",
    "\u201cInvented speech.\u201d",
    "\u201cInvented speech, with a \u2018quote.\u2019\u201d",
    '"Invented straight speech."',
    "Invented aside (in brackets.)",
    "Invented sentence.   ",
], ids=["full_stop", "exclamation", "question", "three_dots", "ellipsis_char", "double_dash",
        "em_dash", "curly_close", "nested_curly_close", "straight_close", "bracket", "trailing_spaces"])
def test_part_ending_in_sentence_punctuation_is_not_cut(part):
    assert part_ends_mid_sentence(part) is False


@pytest.mark.parametrize("part", [
    "Invented clause ends on a comma,",
    "Invented clause ends on a semicolon;",
    "Invented narration before speech:",
    "Invented clause stops mid",
    "\u201cInvented speech stops mid\u201d",
], ids=["comma", "semicolon", "colon", "letter", "letter_then_close"])
def test_part_ending_mid_sentence_is_cut(part):
    assert part_ends_mid_sentence(part) is True


# --- quote_is_cut: splices and non-strings ---------------------------------------------
@pytest.mark.parametrize("quote, expected", [
    ("First invented part. [...] Second invented part.", False),
    ("First invented part stops [...] Second invented part.", True),
    ("First invented part. [...] Second invented part stops", True),
    ("One. [...] Two. [...] Three stops", True),
    (None, False),
    (42, False),
], ids=["all_parts_complete", "first_part_cut", "last_part_cut", "third_part_cut", "none", "not_a_string"])
def test_quote_is_cut(quote, expected):
    assert quote_is_cut(quote) is expected


# --- is_suspect ------------------------------------------------------------------------
@pytest.mark.parametrize("quote, expected", [
    ("Invented line ends on Mr.", True),
    ("Invented line ends on Prof.", True),
    ("\u201cInvented shout!\u201d", True),
    ("\u201cInvented question?\u201d", True),
    ('"Invented shout!"', True),
    ("Invented plain sentence.", False),
    ("\u201cInvented speech.\u201d", False),
    (None, False),
], ids=["mr", "prof", "shout_close", "question_close", "straight_close", "full_stop",
        "full_stop_close", "none"])
def test_is_suspect(quote, expected):
    assert is_suspect(quote) is expected


# --- classify_records ------------------------------------------------------------------
def rec(syn_id, qtype, quote):
    return {"syn_id": syn_id, "question_type": qtype, "source_quote": quote}


def test_classify_records_splits_cut_and_suspects_in_order():
    records = [
        rec("e1", "EX", "Invented clause stops"),             # cut: EX is checked too
        rec("f1", "FR", "Invented sentence."),                # passes
        rec("m1", "MCQ", "\u201cInvented shout!\u201d"),      # suspect
        rec("f2", "FR", "Invented semicolon;"),               # cut
    ]
    cut, suspects = classify_records(records)
    assert [r["syn_id"] for r in cut] == ["e1", "f2"]
    assert [r["syn_id"] for r in suspects] == ["m1"]


def test_cut_quote_is_not_also_a_suspect():
    # Cut (the first part stops mid-sentence) and it ends on ! plus a closing mark
    cut, suspects = classify_records([rec("f1", "FR", "Invented part stops [...] \u201cShout!\u201d")])
    assert [r["syn_id"] for r in cut] == ["f1"]
    assert suspects == []


def test_classify_records_skips_records_without_a_string_quote():
    cut, suspects = classify_records([rec("f1", "FR", None), {"syn_id": "f2", "question_type": "FR"}])
    assert cut == [] and suspects == []


# --- load_records and main -------------------------------------------------------------
def write_jsonl(path, records):
    path.write_text("\n".join(json.dumps(r) for r in records) + "\n\n", encoding="utf-8")
    return path


def test_load_records_skips_blank_lines(tmp_path):
    path = write_jsonl(tmp_path / "run.jsonl", [rec("f1", "FR", "Invented.")])
    assert load_records(path) == [rec("f1", "FR", "Invented.")]


def test_main_reports_counts_and_records_without_quotes(tmp_path, capsys):
    cut_quote = "Invented quote that stops"
    suspect_quote = "\u201cInvented shout!\u201d"
    path = write_jsonl(tmp_path / "run.jsonl", [
        rec("e1", "EX", "Invented sentence."),
        rec("f1", "FR", cut_quote),
        rec("m1", "MCQ", suspect_quote),
    ])
    assert main([str(path)]) == 1
    out = capsys.readouterr().out
    assert "run.jsonl" in out
    assert "EX: 0/1" in out and "FR: 1/1" in out and "MCQ: 0/1" in out
    assert "f1 (FR): cut" in out
    assert "m1 (MCQ): suspect" in out
    assert cut_quote not in out and suspect_quote not in out   # quotes are never printed


def test_main_returns_0_when_only_suspects(tmp_path, capsys):
    path = write_jsonl(tmp_path / "run.jsonl", [rec("m1", "MCQ", "\u201cInvented shout!\u201d")])
    assert main([str(path)]) == 0
    assert "m1 (MCQ): suspect" in capsys.readouterr().out


def test_main_reports_each_file(tmp_path, capsys):
    a = write_jsonl(tmp_path / "round_a.jsonl", [rec("f1", "FR", "Invented.")])
    b = write_jsonl(tmp_path / "round_b.jsonl", [rec("f2", "FR", "Invented stops")])
    assert main([str(a), str(b)]) == 1
    out = capsys.readouterr().out
    assert "round_a.jsonl" in out and "round_b.jsonl" in out
