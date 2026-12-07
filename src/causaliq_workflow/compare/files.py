"""Comparison of file outputs by suffix.

Text outputs are compared after canonicalising line endings and trailing
whitespace, because a table rendered at a fixed precision is portable
across a Python or pandas upgrade while an editor's view of the same file
is not. A CSV cell holding a number is compared as a number, so a change
of float formatting is not reported as a change of value.

Binary images are not compared. They embed dates and library versions, so
byte equality would fail on every upgrade while telling us nothing about
the analysis; they are reported as not comparable, with that reason.

An SVG chart is compared as a drawing: the creation time and the library
version are removed, the identifiers the library generates per artist are
renumbered, the visible labels are compared as text, and the rest of the
document as a digest. Two renders of one chart then match, and a change of
geometry or of a label is reported.
"""

from __future__ import annotations

import csv
import re
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from typing import Any

from causaliq_workflow.compare.report import (
    MISSING,
    ComparisonResult,
    Difference,
)
from causaliq_workflow.compare.values import ValuePolicy, compare_values

__all__ = ["BINARY_SUFFIXES", "TEXT_SUFFIXES", "compare_path"]

TEXT_SUFFIXES = frozenset({".md", ".markdown", ".tex", ".txt"})
"""Suffixes compared as canonicalised text."""

BINARY_SUFFIXES = frozenset({".gif", ".jpeg", ".jpg", ".pdf", ".png"})
"""Suffixes that embed dates and library versions, so are not compared."""

_SVG_SUFFIX = ".svg"
"""Suffix compared as an SVG drawing rather than as plain text."""

_SVG_DATE = re.compile(r"<dc:date>.*?</dc:date>", re.DOTALL)
"""The creation time matplotlib stamps into every document."""

_SVG_VERSION = re.compile(r"(matplotlib) v[\w.\-+]+", re.IGNORECASE)
"""The library version matplotlib names itself with."""

_SVG_ID = re.compile(r'id="([^"]+)"')
"""An identifier matplotlib generates per artist."""

_SVG_REFERENCE = re.compile(
    r'id="(?P<id>[^"]+)"'
    r"|url\(#(?P<url>[^)]+)\)"
    r"|(?:xlink:)?href=\"#(?P<href>[^\"]+)\""
)
"""An identifier declaration or one of the ways a document refers to it."""

_SVG_TEXT = re.compile(r"<text\b[^>]*>(.*?)</text>", re.DOTALL)
"""A text element, whose content is what a reader sees on the chart."""

_TAG = re.compile(r"<[^>]+>")
"""A markup tag, stripped to leave the text a reader sees."""


def compare_path(
    baseline: Path,
    new: Path,
    policy: ValuePolicy | None = None,
) -> ComparisonResult:
    """Compare a baseline file or directory with this run's output.

    Args:
        baseline: Path written by the baseline run.
        new: Path produced by this run.
        policy: Comparison rules; the portable defaults when omitted.

    Returns:
        The differences found, or the reason the output is not
        comparable. A missing baseline is reported rather than raised.
    """
    resolved = policy or ValuePolicy()
    if not baseline.exists():
        return ComparisonResult([], reason="no baseline")
    if baseline.is_dir() and new.is_dir():
        return _compare_directory(baseline, new, resolved)
    if baseline.is_dir() or new.is_dir():
        return ComparisonResult([Difference("output", "directory", "file")])
    return _compare_file(baseline, new, resolved, baseline.name)


def _compare_directory(
    baseline: Path,
    new: Path,
    policy: ValuePolicy,
) -> ComparisonResult:
    """Compare two directories file by file."""
    baseline_files = _relative_files(baseline)
    new_files = _relative_files(new)
    found = _file_set_differences(baseline_files, new_files)
    for name in sorted(baseline_files & new_files):
        outcome = compare_path(baseline / name, new / name, policy)
        if not outcome.is_comparable:
            return ComparisonResult([], reason=f"{name}: {outcome.reason}")
        found.extend(_prefixed(name, outcome.differences))
    return ComparisonResult(found)


def _file_set_differences(
    baseline: set[str],
    new: set[str],
) -> list[Difference]:
    """Return a difference for each file held by one side only."""
    found: list[Difference] = []
    for name in sorted(baseline - new):
        found.append(Difference(f"files.{name}", "file", MISSING))
    for name in sorted(new - baseline):
        found.append(Difference(f"files.{name}", MISSING, "file"))
    return found


def _relative_files(root: Path) -> set[str]:
    """Return the posix-style names of every file below a directory."""
    return {
        path.relative_to(root).as_posix()
        for path in root.rglob("*")
        if path.is_file()
    }


def _prefixed(name: str, differences: list[Difference]) -> list[Difference]:
    """Return differences whose paths name the file they came from."""
    return [replace(item, path=f"{name}:{item.path}") for item in differences]


def _compare_file(
    baseline: Path,
    new: Path,
    policy: ValuePolicy,
    path: str,
) -> ComparisonResult:
    """Compare two files according to the suffix they share."""
    suffix = baseline.suffix.lower()
    if suffix != new.suffix.lower():
        return ComparisonResult([Difference(path, suffix, new.suffix)])
    if suffix == ".csv":
        return ComparisonResult(_csv_differences(baseline, new, policy))
    if suffix == _SVG_SUFFIX:
        return ComparisonResult(_svg_differences(baseline, new, policy))
    if suffix in TEXT_SUFFIXES:
        return ComparisonResult(_text_differences(baseline, new, policy))
    if suffix in BINARY_SUFFIXES:
        return ComparisonResult(
            [], reason=f"'{suffix}' files embed dates and versions"
        )
    return _compare_bytes(baseline, new, path)


def _csv_differences(
    baseline: Path,
    new: Path,
    policy: ValuePolicy,
) -> list[Difference]:
    """Compare two CSV files, header first and then row by row."""
    left = _csv_rows(baseline)
    right = _csv_rows(new)
    if not left or not right:
        return [Difference("rows", len(left), len(right), "empty")]
    found = compare_values(left[0], right[0], policy, "header")
    found.extend(_row_differences(left[1:], right[1:], policy))
    return found


def _csv_rows(path: Path) -> list[list[Any]]:
    """Return a CSV file's rows, with numeric cells parsed."""
    with path.open(newline="", encoding="utf-8") as handle:
        return [[_cell(cell) for cell in row] for row in csv.reader(handle)]


def _cell(text: str) -> Any:
    """Return a cell as a number when its text is numeric."""
    try:
        return float(text)
    except ValueError:
        return text


def _row_differences(
    baseline: list[list[Any]],
    new: list[list[Any]],
    policy: ValuePolicy,
) -> list[Difference]:
    """Compare CSV data rows, reporting a row-count change once."""
    found: list[Difference] = []
    for index in range(min(len(baseline), len(new))):
        found.extend(
            compare_values(
                baseline[index], new[index], policy, f"row{index + 1}"
            )
        )
    if len(baseline) != len(new):
        found.append(Difference("rows", len(baseline), len(new), "length"))
    return found


def _text_differences(
    baseline: Path,
    new: Path,
    policy: ValuePolicy,
) -> list[Difference]:
    """Compare two text files line by line."""
    return compare_values(
        _text_lines(baseline), _text_lines(new), policy, "line"
    )


def _text_lines(path: Path) -> list[str]:
    """Return a text file's lines, canonicalised for comparison."""
    lines = [
        line.rstrip() for line in path.read_text(encoding="utf-8").splitlines()
    ]
    while lines and not lines[-1]:
        lines.pop()
    return lines


def _svg_differences(
    baseline: Path,
    new: Path,
    policy: ValuePolicy,
) -> list[Difference]:
    """Compare two SVG drawings after normalising what matplotlib varies.

    The labels a chart draws are compared as text, so a changed title, tick
    or legend is reported readably. The drawing itself is compared as a
    digest of the normalised document: two renders of the same chart match,
    while a change of geometry is reported without dumping path data into
    the report.
    """
    left = _canonical_svg(baseline)
    right = _canonical_svg(new)
    found = compare_values(
        _svg_labels(left), _svg_labels(right), policy, "label"
    )
    if left != right:
        drawing = Difference(
            "<svg>",
            _digest(left.encode("utf-8")),
            _digest(right.encode("utf-8")),
            "drawing differs",
        )
        found.append(drawing)
    return found


def _canonical_svg(path: Path) -> str:
    """Return an SVG document with the values matplotlib varies removed.

    Matplotlib stamps the creation time and its own version into the
    document's metadata, and generates an identifier per artist from the
    object's address, so two renders of one chart differ in both. The date
    goes, the version is reduced to the library's name, and the identifiers
    are renumbered in document order, which keeps every reference
    consistent with its declaration.
    """
    text = path.read_text(encoding="utf-8")
    text = _SVG_DATE.sub("", text)
    text = _SVG_VERSION.sub(r"\1", text)
    return _renumber_ids(text)


def _renumber_ids(text: str) -> str:
    """Return a document whose generated identifiers are numbered in order."""
    names: dict[str, str] = {}
    for match in _SVG_ID.finditer(text):
        names.setdefault(match.group(1), f"id{len(names)}")
    return _SVG_REFERENCE.sub(lambda match: _renamed(match, names), text)


def _renamed(match: re.Match[str], names: dict[str, str]) -> str:
    """Return one identifier reference under its stable name."""
    kind = match.lastgroup or ""
    stable = names.get(match.group(kind))
    if stable is None:
        return match.group(0)
    if kind == "id":
        return f'id="{stable}"'
    if kind == "url":
        return f"url(#{stable})"
    attribute = "xlink:href" if "xlink:" in match.group(0) else "href"
    return f'{attribute}="#{stable}"'


def _svg_labels(text: str) -> list[str]:
    """Return the visible text of a chart, in drawing order."""
    return [
        _TAG.sub("", match.group(1)).strip()
        for match in _SVG_TEXT.finditer(text)
    ]


def _compare_bytes(
    baseline: Path,
    new: Path,
    path: str,
) -> ComparisonResult:
    """Compare two files byte for byte, reporting digests when they differ."""
    left = baseline.read_bytes()
    right = new.read_bytes()
    if left == right:
        return ComparisonResult([])
    return ComparisonResult(
        [Difference(path, _digest(left), _digest(right), "bytes differ")]
    )


def _digest(data: bytes) -> str:
    """Return a short digest of a file's bytes."""
    return sha256(data).hexdigest()[:12]
