"""Action timing summary for a workflow cache description.

Every entry records how long its action ran in ``provenance.elapsed``.
The sum of those times is the parallelisable work a cache holds, and the
largest single one sets a floor that no number of threads can go below,
so the two together show how much a run could gain from parallelism -
which is what the ``Ceiling`` line reports.
"""

from __future__ import annotations

from typing import Any

from causaliq_workflow.reporting import format_matrix_values

__all__ = ["elapsed_seconds", "format_timings", "summarise_timings"]

Record = dict[str, Any]


def elapsed_seconds(metadata: dict[str, Any]) -> float | None:
    """Return an entry's recorded action time in seconds, if it has one.

    Args:
        metadata: The entry's metadata envelope.

    Returns:
        Elapsed seconds, or None when the entry records no usable time.
    """
    provenance = metadata.get("provenance")
    if not isinstance(provenance, dict):
        return None
    elapsed = provenance.get("elapsed")
    if isinstance(elapsed, bool) or not isinstance(elapsed, (int, float)):
        return None
    return float(elapsed)


def summarise_timings(records: list[Record]) -> Record | None:
    """Summarise the recorded action times of a cache's entries.

    Args:
        records: Description records, each with ``elapsed`` and
            ``matrix_values``.

    Returns:
        Mapping with ``count``, ``total``, ``mean``, ``longest``,
        ``shortest`` and ``ceiling``, or None when no entry recorded a
        time. ``longest`` and ``shortest`` hold the entry's ``elapsed``
        and ``matrix_values``; ``ceiling`` is total divided by longest,
        the best speedup unlimited threads could reach.
    """
    timed = [record for record in records if record["elapsed"] is not None]
    if not timed:
        return None
    total = sum(record["elapsed"] for record in timed)
    longest = max(timed, key=lambda record: record["elapsed"])
    shortest = min(timed, key=lambda record: record["elapsed"])
    return {
        "count": len(timed),
        "total": total,
        "mean": total / len(timed),
        "longest": _timed_entry(longest),
        "shortest": _timed_entry(shortest),
        "ceiling": _ceiling(total, longest["elapsed"]),
    }


def format_timings(summary: Record | None) -> list[str]:
    """Format an action timing summary as report lines.

    Args:
        summary: Mapping returned by :func:`summarise_timings`, or None
            for a cache that recorded no times.

    Returns:
        Report lines without trailing newlines, or an empty list when
        there is nothing to report.
    """
    if summary is None:
        return []
    lines = [
        "Action timings (recorded):",
        "",
        _line("Total", _total(summary)),
        _line("Mean", _duration(summary["mean"])),
        _line("Longest", _describe_timed(summary["longest"])),
        _line("Shortest", _duration(summary["shortest"]["elapsed"])),
    ]
    lines.extend(_ceiling_lines(summary["ceiling"]))
    return lines + [""]


def _timed_entry(record: Record) -> Record:
    """Return the timing fields of one entry record."""
    return {
        "elapsed": record["elapsed"],
        "matrix_values": record["matrix_values"],
    }


def _ceiling(total: float, longest: float) -> float | None:
    """Return the best speedup the timing floor allows, if any."""
    if longest <= 0:
        return None
    return total / longest


def _ceiling_lines(ceiling: float | None) -> list[str]:
    """Return the ceiling line, or nothing when it is undefined."""
    if ceiling is None:
        return []
    return [_line("Ceiling", f"{ceiling:.1f}x with unlimited threads")]


def _total(summary: Record) -> str:
    """Return the total time and the number of entries it covers."""
    entries = "entry" if summary["count"] == 1 else "entries"
    return f"{_duration(summary['total'])} across {summary['count']} {entries}"


def _describe_timed(timed: Record) -> str:
    """Return a duration followed by the entry's matrix values."""
    detail = format_matrix_values(timed["matrix_values"])
    return f"{_duration(timed['elapsed'])}{detail}"


def _duration(seconds: float) -> str:
    """Return a duration as milliseconds, seconds, minutes or hours."""
    if seconds < 1:
        return f"{seconds * 1000:.0f} ms"
    if seconds < 60:
        return f"{seconds:.1f} s"
    if seconds < 3600:
        return f"{seconds / 60:.1f} min"
    return f"{seconds / 3600:.1f} h"


def _line(label: str, text: str) -> str:
    """Return one report line in the description's label column."""
    return f"  {label:<11} : {text}"
