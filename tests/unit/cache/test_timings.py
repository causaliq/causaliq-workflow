"""Unit tests for the cache description's action timing summary."""

from typing import Any

import pytest

from causaliq_workflow.cache.timings import (
    elapsed_seconds,
    format_timings,
    summarise_timings,
)


def _record(elapsed: float | None, network: str = "asia") -> dict[str, Any]:
    """Return a description record with a recorded action time."""
    return {"matrix_values": {"network": network}, "elapsed": elapsed}


def _line(lines: list[str], label: str) -> str:
    """Return the report line that starts with a label."""
    return next(line for line in lines if line.startswith(f"  {label}"))


# A recorded elapsed time is read from the provenance block.
def test_elapsed_seconds_reads_provenance() -> None:
    assert elapsed_seconds({"provenance": {"elapsed": 12.5}}) == 12.5


# Metadata without a provenance block records no time.
def test_elapsed_seconds_without_provenance() -> None:
    assert elapsed_seconds({}) is None
    assert elapsed_seconds({"provenance": None}) is None


# Unusable elapsed values are ignored rather than reported.
@pytest.mark.parametrize("value", [None, "12.5", True, [1]])
def test_elapsed_seconds_ignores_unusable_values(value: Any) -> None:
    assert elapsed_seconds({"provenance": {"elapsed": value}}) is None


# A cache whose entries recorded no time has no summary.
def test_summarise_timings_without_times() -> None:
    assert summarise_timings([_record(None)]) is None


# The summary totals the times and reports the extremes.
def test_summarise_timings_reports_totals() -> None:
    records = [_record(10.0), _record(30.0, "cancer"), _record(20.0)]

    summary = summarise_timings(records)

    assert summary is not None
    assert summary["count"] == 3
    assert summary["total"] == 60.0
    assert summary["mean"] == 20.0
    assert summary["longest"] == {
        "elapsed": 30.0,
        "matrix_values": {"network": "cancer"},
    }
    assert summary["shortest"]["elapsed"] == 10.0
    assert summary["ceiling"] == 2.0


# Entries that recorded no time are left out of the summary.
def test_summarise_timings_skips_untimed_entries() -> None:
    summary = summarise_timings([_record(None), _record(10.0), _record(30.0)])

    assert summary is not None
    assert summary["count"] == 2
    assert summary["total"] == 40.0


# A zero-duration entry leaves the ceiling undefined.
def test_summarise_timings_without_a_ceiling() -> None:
    summary = summarise_timings([_record(0.0)])
    assert summary is not None

    assert summary["ceiling"] is None
    lines = format_timings(summary)
    assert not any(line.startswith("  Ceiling") for line in lines)


# A cache with no recorded times prints no timing section.
def test_format_timings_without_summary() -> None:
    assert format_timings(None) == []


# The report lines carry the totals, the extremes and the ceiling.
def test_format_timings_reports_lines() -> None:
    summary = summarise_timings([_record(10.0), _record(50.0, "sports")])
    assert summary is not None

    lines = format_timings(summary)

    assert lines[0] == "Action timings (recorded):"
    assert _line(lines, "Total").endswith("1.0 min across 2 entries")
    assert _line(lines, "Mean").endswith("30.0 s")
    assert _line(lines, "Longest").endswith("50.0 s [network=sports]")
    assert _line(lines, "Shortest").endswith("10.0 s")
    assert _line(lines, "Ceiling").endswith("1.2x with unlimited threads")


# A single timed entry is reported in the singular.
def test_format_timings_single_entry() -> None:
    summary = summarise_timings([_record(5.0)])
    assert summary is not None

    assert _line(format_timings(summary), "Total").endswith(
        "5.0 s across 1 entry"
    )


# Durations are shown in the unit that reads best.
@pytest.mark.parametrize(
    ("seconds", "expected"),
    [(0.25, "250 ms"), (12.5, "12.5 s"), (90.0, "1.5 min"), (7200.0, "2.0 h")],
)
def test_duration_units(seconds: float, expected: str) -> None:
    from causaliq_workflow.cache.timings import _duration

    assert _duration(seconds) == expected
