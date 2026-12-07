"""Comparison results: verdicts, differences and report payloads.

A comparison produces one :class:`OutputComparison` per declared output.
It never raises because a value differs: differences are recorded as
:class:`Difference` entries and one :class:`Verdict`, and the caller
decides what a verdict means for the run. Formatting lives here so the
step log, the JSON report and the tests word a difference the same way.
"""

from dataclasses import dataclass, field
from enum import Enum
from typing import Any

__all__ = [
    "MISSING",
    "ComparisonResult",
    "Difference",
    "OutputComparison",
    "Verdict",
    "count_verdicts",
    "format_summary_line",
    "numeric_delta",
]

_FORMAT_LIMIT = 60
"""Characters of a value's text form kept in a difference line."""

_SUMMARY_LIMIT = 5
"""Differences per output retained in a summary or report payload."""


class _Missing:
    """Sentinel for a key or element present on one side only."""

    def __repr__(self) -> str:
        """Return the placeholder printed for a missing key."""
        return "<missing>"


MISSING = _Missing()
"""Placeholder for a key or element that one side does not hold."""


class Verdict(Enum):
    """Outcome of comparing one declared output with its baseline.

    Only :attr:`DIFFERENT` fails a compare run. A missing baseline and an
    output that cannot be compared are reported, because both are facts
    the reader has to act on, but neither is evidence of a regression.
    A run in which nothing had a baseline is refused by the CLI rather
    than passing quietly.

    :attr:`SKIPPED` records an output whose step produced nothing: the
    baseline held no entry for its key either, so the two runs agree that
    there is nothing to compare. A baseline that *does* hold the entry is
    reported as different, because the run has stopped producing an
    output it used to produce.
    """

    IDENTICAL = "identical"
    DIFFERENT = "different"
    NOT_COMPARABLE = "not comparable"
    NO_BASELINE = "no baseline"
    EXOGENOUS = "exogenous"
    SKIPPED = "skipped"

    @property
    def is_failure(self) -> bool:
        """Return True when the verdict fails a compare run."""
        return self is Verdict.DIFFERENT


def numeric_delta(baseline: Any, new: Any) -> float | None:
    """Return ``new - baseline`` for two numbers, or None otherwise.

    Args:
        baseline: Baseline value.
        new: Newly produced value.

    Returns:
        The signed difference when both values are real numbers, else
        None. Booleans are not numbers here, so a flag never reports a
        deviation.
    """
    if _is_number(baseline) and _is_number(new):
        return float(new) - float(baseline)
    return None


@dataclass(frozen=True)
class Difference:
    """One field-level difference between a baseline and a new value.

    Attributes:
        path: Location of the value, such as ``result.shd``.
        baseline: Baseline value, or :data:`MISSING`.
        new: Newly produced value, or :data:`MISSING`.
        note: Optional remark, such as ``length``.
    """

    path: str
    baseline: Any
    new: Any
    note: str = ""

    def format(self, limit: int = _FORMAT_LIMIT) -> str:
        """Return the difference as one report line.

        Args:
            limit: Characters of each value's text form to keep.

        Returns:
            Text such as ``result.shd: baseline 12, new 13``.
        """
        text = (
            f"{self.path}: baseline {_short(self.baseline, limit)}, "
            f"new {_short(self.new, limit)}"
        )
        if not self.note:
            return text
        return f"{text} ({self.note})"

    def to_payload(self) -> dict[str, Any]:
        """Return a JSON-serialisable record of the difference.

        Returns:
            Mapping with ``path``, ``baseline``, ``new`` and ``note``.
        """
        return {
            "path": self.path,
            "baseline": _json_safe(self.baseline),
            "new": _json_safe(self.new),
            "note": self.note,
        }


@dataclass(frozen=True)
class ComparisonResult:
    """Differences found in one comparison, or why it could not run.

    Comparators return this rather than a verdict: whether a difference
    fails a run, and how an incomparable output is reported, are decisions
    for the caller that owns the run.

    Attributes:
        differences: Field-level differences, empty when the two sides
            compare equal.
        reason: Why the comparison could not be made, empty when it was.
    """

    differences: list[Difference] = field(default_factory=list)
    reason: str = ""

    @property
    def is_comparable(self) -> bool:
        """Return True when the two sides could be compared."""
        return not self.reason


@dataclass
class OutputComparison:
    """Comparison of one declared output with its baseline.

    Attributes:
        output: The step's declared ``output``, as the workflow wrote it.
        kind: What was compared, such as ``cache`` or ``directory``.
        verdict: Outcome of the comparison.
        differences: Field-level differences, empty when identical.
        detail: Reason carried by a verdict other than differing, such
            as why an output could not be compared.
    """

    output: str
    kind: str
    verdict: Verdict
    differences: list[Difference] = field(default_factory=list)
    detail: str = ""

    @property
    def difference_count(self) -> int:
        """Return how many field-level differences were recorded."""
        return len(self.differences)

    @property
    def max_deviation(self) -> float | None:
        """Return the largest absolute numeric difference, if any.

        Returns:
            The maximum absolute delta across numeric differences, or
            None when no difference compared two numbers.
        """
        deltas = [
            abs(delta)
            for delta in (
                numeric_delta(diff.baseline, diff.new)
                for diff in self.differences
            )
            if delta is not None
        ]
        return max(deltas) if deltas else None

    def summary(self) -> str:
        """Return a one-line description of the comparison.

        Returns:
            Text such as ``results/x.db: 2 differences (maximum
            deviation 0.01)``.
        """
        if self.verdict is Verdict.DIFFERENT:
            return self._difference_text()
        if self.detail:
            return f"{self.output}: {self.verdict.value} ({self.detail})"
        return f"{self.output}: {self.verdict.value}"

    def detail_lines(self, limit: int = _SUMMARY_LIMIT) -> list[str]:
        """Return formatted difference lines, capped at ``limit``.

        Args:
            limit: Maximum number of differences to list.

        Returns:
            Indented lines, followed by an omitted-count note when
            differences were dropped.
        """
        lines = [
            f"  {difference.format()}"
            for difference in self.differences[:limit]
        ]
        remaining = self.difference_count - limit
        if remaining > 0:
            lines.append(f"  ... and {remaining} more")
        return lines

    def to_payload(self, limit: int = _SUMMARY_LIMIT) -> dict[str, Any]:
        """Return a JSON-serialisable record of the comparison.

        Args:
            limit: Maximum number of differences to include.

        Returns:
            Mapping with the verdict, the difference count, the first
            ``limit`` differences and the verdict's reason.
        """
        return {
            "output": self.output,
            "kind": self.kind,
            "verdict": self.verdict.name,
            "difference_count": self.difference_count,
            "differences": [
                difference.to_payload()
                for difference in self.differences[:limit]
            ],
            "detail": self.detail,
        }

    def _difference_text(self) -> str:
        """Return the summary text for a differing output."""
        count = self.difference_count
        noun = "difference" if count == 1 else "differences"
        text = f"{self.output}: {count} {noun}"
        deviation = self.max_deviation
        if deviation is None:
            return text
        return f"{text} (maximum deviation {deviation:.3g})"


def count_verdicts(
    comparisons: list[OutputComparison],
) -> dict[Verdict, int]:
    """Count comparisons per verdict.

    Args:
        comparisons: Comparisons made during one run.

    Returns:
        Mapping of verdict to count, holding only verdicts that occur.
    """
    counts: dict[Verdict, int] = {}
    for comparison in comparisons:
        counts[comparison.verdict] = counts.get(comparison.verdict, 0) + 1
    return counts


def format_summary_line(comparisons: list[OutputComparison]) -> str:
    """Return the run-level compare summary fragment.

    Args:
        comparisons: Comparisons made during one run.

    Returns:
        Text such as ``COMPARED 6 outputs: 5 identical, 1 not
        comparable``, or ``no outputs compared`` when the run declared
        none.
    """
    if not comparisons:
        return "no outputs compared"
    counts = count_verdicts(comparisons)
    parts = [
        f"{counts[verdict]} {verdict.value}"
        for verdict in Verdict
        if counts.get(verdict)
    ]
    noun = "output" if len(comparisons) == 1 else "outputs"
    return f"COMPARED {len(comparisons)} {noun}: {', '.join(parts)}"


def _is_number(value: Any) -> bool:
    """Return True for a real number, excluding booleans."""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _short(value: Any, limit: int) -> str:
    """Return a value's text form, shortened to ``limit`` characters."""
    text = repr(value)
    if len(text) <= limit:
        return text
    return text[: limit - 3] + "..."


def _json_safe(value: Any) -> Any:
    """Return a value the json module can serialise."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    return repr(value)
