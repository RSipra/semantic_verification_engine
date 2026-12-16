"""Unit tests for scripts/dev/adr_drift_scope.py (no git; a small map and ADR set in tmp_path)."""

import pytest

from scripts.dev.adr_drift_scope import check_map, load_adrs, load_map, matches, scope_changes

MAP = """# ADR Scope Map

## Scope

| ADR | Scope |
|-|-|
| P1-001 | `src/game_app/` |
| P2-018 | `src/game_app/session_storage.py` |
| P2-013 | `src/core/a.py`, `src/core/b.py` |
| P2-009 | `data/*.dvc` |
| P2-016 | None (deferred) |

---

## Paths with no ADR

- `docs/`, `README.md`

---
"""

ADRS = {
    "ADR-P1-001.md": "# ADR-P1-001: Game design (MVC)\n\n**Status:** ✅ Accepted <br>\n",
    "ADR-P2-018.md": "# ADR-P2-018: Stateless game\n\n**Status:** 🚧 Proposed<br>\n",
    "ADR-P2-013.md": "# ADR-P2-013: Centralized SBERT\n\n**Status:** ✅ Accepted\n",
    "ADR-P2-009.md": "# ADR-P2-009: DVC on GCS\n\n**Status:** ✅ Accepted\n",
    "ADR-P2-016.md": "# ADR-P2-00X: Manual swimlane\n\n**Status:** ⏳ Deferred\n",  # wrong heading ID
    "ADR-P2-026_specs.md": "# ADR-P2-026 Specification\n",  # not an ADR; must be ignored
}

REPO_FILES = ["src/game_app/view.py", "src/game_app/session_storage.py",
              "src/core/a.py", "data/06_books.dvc"]  # src/core/b.py deliberately missing


@pytest.fixture
def sources(tmp_path):
    map_path = tmp_path / "ADR_SCOPE_MAP.md"
    map_path.write_text(MAP, encoding="utf-8")
    adr_dir = tmp_path / "adrs"
    adr_dir.mkdir()
    for name, text in ADRS.items():
        (adr_dir / name).write_text(text, encoding="utf-8")
    scope, no_adr = load_map(map_path)
    return scope, no_adr, load_adrs(adr_dir)


@pytest.mark.parametrize("pattern, path, expected", [
    ("src/game_app/", "src/game_app/view.py", True),       # folder prefix
    ("src/game_app/", "src/game_apps/x.py", False),        # prefix needs the slash
    ("data/*.dvc", "data/06_books.dvc", True),             # glob
    ("src/core/a.py", "src/core/a.py", True),              # exact
    ("src/core/a.py", "src/core/a.pyc", False),            # exact, not prefix
])
def test_matches(pattern, path, expected):
    assert matches(pattern, path) is expected


def test_load_map(sources):
    scope, no_adr, _ = sources
    assert scope["P2-013"] == ["src/core/a.py", "src/core/b.py"]   # multi-path cell split
    assert scope["P2-016"] == []                                   # None (reason)
    assert no_adr == ["docs/", "README.md"]


def test_load_adrs_reads_title_status_and_skips_specs(sources):
    _, _, adrs = sources
    assert adrs["P2-018"].title == "Stateless game"
    assert adrs["P2-018"].status == "🚧 Proposed"                  # <br> stripped
    assert "P2-026" not in adrs


def test_scope_changes_takes_union_and_reports_unmapped(sources):
    scope, no_adr, _ = sources
    by_adr, unmapped = scope_changes(
        ["src/game_app/session_storage.py", "scripts/new_tool.py", "docs/README.md"],
        scope, no_adr)
    assert by_adr == {"P1-001": ["src/game_app/session_storage.py"],
                      "P2-018": ["src/game_app/session_storage.py"]}
    assert unmapped == ["scripts/new_tool.py"]                      # docs/ is listed as no-ADR


def test_check_map_finds_each_kind_of_problem(sources):
    scope, _, adrs = sources
    scope = {**scope, "P9-999": []}                                 # row with no ADR file
    adrs = {k: v for k, v in adrs.items() if k != "P2-009"}         # ADR file removed
    problems = check_map(scope, adrs, REPO_FILES)
    assert "Map row P2-009 names no ADR file" in problems
    assert "Map row P9-999 names no ADR file" in problems
    assert "ADR-P2-013: `src/core/b.py` matches no file (moved or renamed?)" in problems
    assert "ADR-P2-016: heading says ADR-P2-00X" in problems


def test_check_map_reports_adr_without_row(sources):
    scope, _, adrs = sources
    scope = {k: v for k, v in scope.items() if k != "P1-001"}
    assert "ADR-P1-001 has no row in the scope map" in check_map(scope, adrs, REPO_FILES)


def test_load_map_fails_loudly_without_scope_table(tmp_path):
    path = tmp_path / "empty.md"
    path.write_text("# nothing here\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_map(path)
