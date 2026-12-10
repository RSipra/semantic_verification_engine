"""
ADR drift scope: which ADRs to check for a set of changed files.
-----------------------------------------------------------------
Two sources, each owning one thing (derive, never duplicate):
    docs/adrs/ADR_SCOPE_MAP.md   which paths each ADR governs (scope)
    docs/adrs/ADR-*.md           each ADR's title and status

The path -> ADR lookup is built here at run time, never stored.

Every run also checks the map against the ADRs and the code:
    - every ADR file has a map row, and every row names an ADR file
    - every scope path matches at least one file in the repo
    - every ADR heading ID matches its file name

Usage (from the repo root):
    python scripts/dev/adr_drift_scope.py              # uncommitted changes vs HEAD
    python scripts/dev/adr_drift_scope.py <ref>        # everything changed since <ref>,
                                                       # uncommitted changes included
    python scripts/dev/adr_drift_scope.py --files a.py b.py   # explicit list, no git
    python scripts/dev/adr_drift_scope.py --check      # map checks only; exit 1 on failure

Matching rules:
    - `folder/`      prefix match
    - `*` / `?`      glob (fnmatch; `*` also crosses `/`)
    - anything else  exact path
A file takes the ADRs of EVERY row it matches (union): checking one ADR too
many is cheap; missing one is the failure this script exists to prevent.

Stdlib only.
"""

from __future__ import annotations

import argparse
import fnmatch
import os
import re
import subprocess
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

DEFAULT_MAP = Path("docs/adrs/ADR_SCOPE_MAP.md")
DEFAULT_ADR_DIR = Path("docs/adrs")
SCOPE_HEADING = "## Scope"
NO_ADR_HEADING = "## Paths with no ADR"

ADR_ID = re.compile(r"P\d-\d{3}")
ADR_FILE = re.compile(r"ADR-(P\d-\d{3})\.md$")  # excludes e.g. ADR-P2-026_specs.md
BACKTICKED = re.compile(r"`([^`]+)`")
HEADING = re.compile(r"^#\s+ADR-(\S+?):\s*(.*)$")
STATUS = re.compile(r"\*\*Status:\*\*\s*(.*)$")


@dataclass(frozen=True)
class AdrRecord:
    """Title and status as written in the ADR file."""
    adr: str
    title: str
    status: str
    heading_id: str  # the ID written in the heading; should equal `adr`


# ---------- reading the sources ----------

def _section_lines(lines: list[str], heading: str) -> list[str]:
    """Lines between `heading` and the next `## ` heading or `---` rule."""
    out: list[str] = []
    in_section = False
    for line in lines:
        if line.startswith(heading):
            in_section = True
            continue
        if in_section and (line.startswith("## ") or line.strip() == "---"):
            break
        if in_section:
            out.append(line)
    return out


def load_map(map_path: Path) -> tuple[dict[str, list[str]], list[str]]:
    """
    Parse the scope map.

    Returns:
        scope: {ADR id: [path patterns]}; an empty list means `None (reason)`
        no_adr: path patterns that intentionally have no ADR

    Raises:
        ValueError: if the Scope table has no rows (heading renamed or table moved).
    """
    lines = map_path.read_text(encoding="utf-8").splitlines()

    scope: dict[str, list[str]] = {}
    for line in _section_lines(lines, SCOPE_HEADING):
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 2 or not ADR_ID.fullmatch(cells[0]):
            continue  # header and separator rows
        scope[cells[0]] = BACKTICKED.findall(cells[1])
    if not scope:
        raise ValueError(f"No rows found under '{SCOPE_HEADING}' in {map_path}")

    no_adr = [p for line in _section_lines(lines, NO_ADR_HEADING)
              for p in BACKTICKED.findall(line)]
    return scope, no_adr


def load_adrs(adr_dir: Path) -> dict[str, AdrRecord]:
    """Read title and status from every ADR-P?-???.md file in `adr_dir`."""
    records: dict[str, AdrRecord] = {}
    for path in sorted(adr_dir.glob("ADR-*.md")):
        m = ADR_FILE.search(path.name)
        if not m:
            continue
        title, status, heading_id = "", "", ""
        for line in path.read_text(encoding="utf-8").splitlines():
            if not title and (h := HEADING.match(line)):
                heading_id, title = h.group(1), h.group(2).strip()
            elif not status and (s := STATUS.search(line)):
                status = s.group(1).replace("<br>", "").strip()
            if title and status:
                break
        records[m.group(1)] = AdrRecord(m.group(1), title, status, heading_id)
    return records


def repo_files() -> list[str]:
    """Tracked files (git), or a filesystem walk when git is unavailable."""
    try:
        out = subprocess.run(["git", "ls-files"], capture_output=True,
                             text=True, check=True).stdout
        return out.splitlines()
    except (subprocess.CalledProcessError, FileNotFoundError):
        files = []
        for root, dirs, names in os.walk("."):
            dirs[:] = [d for d in dirs if d != ".git"]
            files += [os.path.relpath(os.path.join(root, n)).replace(os.sep, "/") for n in names]
        return files


def changed_files(ref: str) -> list[str]:
    """
    Files changed between `ref` and the working tree (committed + uncommitted),
    plus untracked files. Paths are repo-relative.
    """
    diff = subprocess.run(["git", "diff", "--name-only", ref],
                          capture_output=True, text=True, check=True).stdout
    untracked = subprocess.run(["git", "ls-files", "--others", "--exclude-standard"],
                               capture_output=True, text=True, check=True).stdout
    return sorted({p for p in (diff + untracked).splitlines() if p.strip()})


# ---------- logic ----------

def matches(pattern: str, path: str) -> bool:
    """True if a repo-relative `path` falls under a map `pattern`."""
    if any(ch in pattern for ch in "*?["):
        return fnmatch.fnmatch(path, pattern)
    if pattern.endswith("/"):
        return path.startswith(pattern)
    return path == pattern


def check_map(scope: dict[str, list[str]], adrs: dict[str, AdrRecord],
              files: list[str]) -> list[str]:
    """Return one line per problem; an empty list means the map is consistent."""
    problems: list[str] = []
    for adr in sorted(set(adrs) - set(scope)):
        problems.append(f"ADR-{adr} has no row in the scope map")
    for adr in sorted(set(scope) - set(adrs)):
        problems.append(f"Map row {adr} names no ADR file")
    for adr, patterns in sorted(scope.items()):
        for pattern in patterns:
            if not any(matches(pattern, f) for f in files):
                problems.append(f"ADR-{adr}: `{pattern}` matches no file (moved or renamed?)")
    for adr, rec in sorted(adrs.items()):
        if rec.heading_id and rec.heading_id != adr:
            problems.append(f"ADR-{adr}: heading says ADR-{rec.heading_id}")
    return problems


def scope_changes(changed: list[str], scope: dict[str, list[str]], no_adr: list[str]
                  ) -> tuple[dict[str, list[str]], list[str]]:
    """
    Map changed files to ADRs.

    Returns:
        by_adr: {ADR id: [changed files in its scope]}
        unmapped: changed files matched by no ADR row and not listed as having no ADR
    """
    by_adr: dict[str, set[str]] = defaultdict(set)
    unmapped: list[str] = []
    for path in changed:
        hit = False
        for adr, patterns in scope.items():
            if any(matches(p, path) for p in patterns):
                by_adr[adr].add(path)
                hit = True
        if not hit and not any(matches(p, path) for p in no_adr):
            unmapped.append(path)
    return {adr: sorted(fs) for adr, fs in sorted(by_adr.items())}, sorted(unmapped)


# ---------- output ----------

def report(by_adr: dict[str, list[str]], unmapped: list[str],
           adrs: dict[str, AdrRecord], n_changed: int) -> str:
    """ADRs to check (title and status from the ADR file), then files the map misses."""
    out = [f"{n_changed} changed file(s) -> {len(by_adr)} ADR(s) to check", ""]
    for adr, files in by_adr.items():
        rec = adrs.get(adr)
        out.append(f"ADR-{adr}  {rec.title}" if rec else f"ADR-{adr}  (no ADR file)")
        if rec and rec.status:
            out.append(f"    status: {rec.status}")
        out.extend(f"    - {f}" for f in files)
    if unmapped:
        out += ["", "Not covered by the map (add to an ADR row, or to 'Paths with no ADR'):"]
        out.extend(f"    - {f}" for f in unmapped)
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="List the ADRs to check for changed files.")
    parser.add_argument("ref", nargs="?", default="HEAD",
                        help="git ref to diff against (default: HEAD = uncommitted changes only)")
    parser.add_argument("--files", nargs="+", help="explicit changed paths; skips git diff")
    parser.add_argument("--check", action="store_true",
                        help="run the map checks only; exit 1 if any fail")
    parser.add_argument("--map", type=Path, default=DEFAULT_MAP)
    parser.add_argument("--adr-dir", type=Path, default=DEFAULT_ADR_DIR)
    args = parser.parse_args(argv)

    scope, no_adr = load_map(args.map)
    adrs = load_adrs(args.adr_dir)
    problems = check_map(scope, adrs, repo_files())

    if not args.check:
        try:
            changed = sorted(set(args.files)) if args.files else changed_files(args.ref)
        except subprocess.CalledProcessError as e:
            print(f"git failed: {e.stderr.strip()}", file=sys.stderr)
            changed = []
        if changed:
            by_adr, unmapped = scope_changes(changed, scope, no_adr)
            print(report(by_adr, unmapped, adrs, len(changed)))
        else:
            print("No changed files.")
        print()

    if problems:
        print(f"Map checks: {len(problems)} problem(s)")
        print("\n".join(f"    - {p}" for p in problems))
    else:
        print("Map checks: OK")
    return 1 if (args.check and problems) else 0


if __name__ == "__main__":
    sys.exit(main())
