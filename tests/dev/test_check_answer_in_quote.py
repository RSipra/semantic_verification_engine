"""Unit tests for scripts/dev/check_answer_in_quote.py (invented names and quotes; files in tmp_path)."""

import json

import pytest

from scripts.dev.check_answer_in_quote import (answer_in_quote, distinctive_words, flag_records,
                                               load_records, main, normalise)


# --- normalise -------------------------------------------------------------------------
def test_normalise_lowercases_straightens_quotes_and_collapses_spaces():
    assert normalise("  “Orrin’s”   LAMP\u2018s\n ") == "\"orrin's\" lamp's"


# --- distinctive_words -----------------------------------------------------------------
@pytest.mark.parametrize("answer, expected", [
    ("Orrin Vale", ["orrin", "vale"]),
    ("The Glimmer Map", ["glimmer"]),               # article and "map" are generic
    ("Professor Quillby", ["quillby"]),             # titles are generic
    ("Brightwater Potion", ["brightwater"]),        # kinds of magic are generic
    ("Hushing Charm", ["hushing"]),
    ("Fifth year", ["fifth"]),                      # "year" is generic
    ("Seven years", []),                            # number words are generic
    ("Orrin Vale's lantern", ["orrin", "vale", "lantern"]),   # trailing 's dropped
    ("Orrin Vale’s", ["orrin", "vale"]),            # curly apostrophe too
    ("Thorne-Ashby", ["thorne-ashby"]),             # a hyphenated name stays one word
])
def test_distinctive_words(answer, expected):
    assert distinctive_words(answer) == expected


# --- answer_in_quote -------------------------------------------------------------------
@pytest.mark.parametrize("answer, quote", [
    ("A small green one", '"A small green one," said Pell.'),             # whole answer, any case
    ("Seven years", "The shop has been closed for seven years."),       # whole answer, no distinctive words
    ("The Lantern Room", "They hid in the lantern room."),
    ("A year", "It took one year."),                               # leading article dropped
    ("Orrin Vale", "Vale said nothing at all."),                   # one part of a name is enough
    ("Orrin Vale", "Nobody touched Vale's lantern."),               # possessive in the quote
    ("O'Dell", "O’Dell left before dawn."),                         # curly apostrophe in the quote
    ("Brightwater Potion", "He drank the Brightwater every week."),
])
def test_answer_found(answer, quote):
    assert answer_in_quote(answer, quote)


@pytest.mark.parametrize("answer, quote", [
    ("Brightwater Potion", "Quillby's tonic is the only potion that helps my cough."),  # described, not named
    ("The Glimmer Map", "The map was drawn on old parchment."),         # only a generic word shared
    ("Hushing Charm", "A tricky charm that stops a door from creaking."),
    ("Orrin Vale", "The knocking in the attic was made by me."),           # the answer is the speaker
    ("Orrin Vale", "Valentine waved from the hill."),             # whole words only
    ("Seven years", "The shop has been closed for six years."),
    ("", "Anything at all."),                                       # an empty answer states nothing
])
def test_answer_not_found(answer, quote):
    assert not answer_in_quote(answer, quote)


# --- flag_records ----------------------------------------------------------------------
def rec(syn_id, qtype, answer, quote):
    return {"syn_id": syn_id, "question_type": qtype, "answer": answer, "source_quote": quote}


def test_flag_records_returns_fr_and_mcq_misses_in_order():
    records = [
        rec("r1", "MCQ", "Brightwater Potion", "The potion he brews."),
        rec("r2", "FR", "Orrin Vale", "Vale said nothing."),
        rec("r3", "FR", "Orrin Vale", "It was made by me."),
    ]
    assert flag_records(records) == [
        {"syn_id": "r1", "question_type": "MCQ", "answer": "Brightwater Potion"},
        {"syn_id": "r3", "question_type": "FR", "answer": "Orrin Vale"},
    ]


def test_flag_records_skips_ex():
    assert flag_records([rec("e1", "EX", "Because the door was charmed shut.", "Nothing here.")]) == []


# --- files and main --------------------------------------------------------------------
def write_jsonl(path, records):
    path.write_text("\n".join(json.dumps(r) for r in records) + "\n\n", encoding="utf-8")
    return path


def test_load_records_skips_blank_lines(tmp_path):
    path = write_jsonl(tmp_path / "run.jsonl", [rec("r1", "FR", "Vale", "Vale.")])
    assert load_records(path) == [rec("r1", "FR", "Vale", "Vale.")]


def test_main_reports_counts_and_flagged_records_without_quotes(tmp_path, capsys):
    quote = "Quillby's tonic is the only potion that helps."
    path = write_jsonl(tmp_path / "run.jsonl", [
        rec("e1", "EX", "Because it was late.", "Nothing."),
        rec("f1", "FR", "Orrin Vale", "Vale said nothing."),
        rec("m1", "MCQ", "Brightwater Potion", quote),
    ])
    assert main([str(path)]) == 1
    out = capsys.readouterr().out
    assert "run.jsonl" in out
    assert "FR: 0/1" in out and "MCQ: 1/1" in out
    assert "m1" in out and "Brightwater Potion" in out
    assert quote not in out                                # quotes are never printed


def test_main_returns_0_when_nothing_is_flagged(tmp_path, capsys):
    path = write_jsonl(tmp_path / "run.jsonl", [rec("f1", "FR", "Orrin Vale", "Vale said nothing.")])
    assert main([str(path)]) == 0
    assert "FR: 0/1" in capsys.readouterr().out


def test_main_reports_each_file(tmp_path, capsys):
    a = write_jsonl(tmp_path / "round_a.jsonl", [rec("f1", "FR", "Vale", "Vale.")])
    b = write_jsonl(tmp_path / "round_b.jsonl", [rec("f2", "FR", "Vale", "Me.")])
    assert main([str(a), str(b)]) == 1
    out = capsys.readouterr().out
    assert "round_a.jsonl" in out and "round_b.jsonl" in out
