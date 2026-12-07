"""Compare-mode command-line helpers.

These live apart from the command module so that module stays within its
size limit, and so the compare surface can be tested without building an
executor. A helper returns the message it wants reported rather than
printing it, so the command module keeps a single way of writing to the
terminal.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

import click

if TYPE_CHECKING:  # pragma: no cover
    from causaliq_workflow.compare.session import CompareOptions

__all__ = [
    "COMPARE_FAILED_EXIT_CODE",
    "NOTHING_COMPARED_MESSAGE",
    "check_threads",
    "close_session",
    "compare_options",
    "summarise",
    "write_report",
]

COMPARE_FAILED_EXIT_CODE = 3
"""Exit code of a compare run in which at least one output differed."""

NOTHING_COMPARED_MESSAGE = (
    "no baseline was found for any output, so nothing was compared. Run "
    "the workflow once with --mode=run, from the directory its paths are "
    "relative to, then compare it again."
)
"""Reason reported when a compare run had nothing to compare against."""


def check_threads(mode: str, threads: int) -> None:
    """Refuse a parallel compare run, which is not yet reproducible.

    A randomised workflow does not reproduce itself across thread counts
    until the random stream is thread-independent, so a parallel compare
    would report differences that are not regressions.

    Args:
        mode: Execution mode requested.
        threads: Number of matrix jobs one step may run in parallel.

    Raises:
        click.ClickException: If compare mode was asked for with more
            than one thread.
    """
    if mode != "compare" or threads <= 1:
        return
    raise click.ClickException(
        "compare mode runs one thread: a randomised workflow does not yet "
        "reproduce itself at --threads>1, so its differences would not be "
        "regressions. Re-run with --threads=1."
    )


def compare_options(
    mode: str,
    baseline_root: Path | None,
    compare_dir: Path | None,
    compare_sf: int,
    strict: bool,
    keep: bool,
) -> "CompareOptions | None":
    """Return the compare options a run needs, or None when not comparing.

    Args:
        mode: Execution mode requested.
        baseline_root: Directory the baseline lives under, if not the
            workflow's own layout.
        compare_dir: Directory for the temporary root.
        compare_sf: Significant figures used to compare numbers.
        strict: Compare numbers exactly and versions as data.
        keep: Retain the temporary area after the run.

    Returns:
        The options a compare run opens its session with, otherwise None.
    """
    if mode != "compare":
        return None
    from causaliq_workflow.compare.session import CompareOptions
    from causaliq_workflow.compare.values import ValuePolicy

    return CompareOptions(
        baseline_root=str(baseline_root) if baseline_root else None,
        compare_dir=str(compare_dir) if compare_dir else None,
        policy=ValuePolicy(sf=compare_sf, strict=strict),
        keep=keep,
    )


def summarise(executor: Any) -> tuple[int, str]:
    """Return the exit code and summary line of a finished run.

    Args:
        executor: Executor whose session holds the comparisons.

    Returns:
        The exit code, 3 when an output differed and 0 otherwise, with
        the summary line to report. A run that did not compare returns
        ``(0, "")``.
    """
    session = executor.compare
    if session is None:
        return 0, ""
    text = "\n".join([session.summary(), *_detail_lines(session)])
    if session.failed:
        return COMPARE_FAILED_EXIT_CODE, text
    return 0, text


def _detail_lines(session: Any) -> list[str]:
    """Return a detail block for every output that differed.

    Args:
        session: Compare session holding the run's comparisons.

    Returns:
        One summary line per differing output, followed by its first few
        field-level differences, or nothing when every output matched.
    """
    lines: list[str] = []
    for item in session.comparisons:
        if not item.verdict.is_failure:
            continue
        lines.append(f"  {item.summary()}")
        lines.extend(item.detail_lines())
    return lines


def close_session(executor: Any) -> tuple[int, str]:
    """Close the run's compare session and report a problem with it.

    A run in which no output had a baseline compared nothing, so it is
    refused rather than passed: a forgotten ``--mode=run`` must not look
    like reproducibility.

    Args:
        executor: Executor that owns the session.

    Returns:
        The exit code, 1 when a baseline artefact changed during the run
        or when nothing was compared at all, and 0 otherwise, with the
        message to report.
    """
    session = executor.compare
    nothing_compared = bool(session is not None and session.compared_nothing)
    error = executor.close_compare()
    if error:
        return 1, error
    if nothing_compared:
        return 1, NOTHING_COMPARED_MESSAGE
    return 0, ""


def write_report(executor: Any, report: Path | None) -> None:
    """Write the compare result as JSON, when a report was asked for.

    Args:
        executor: Executor whose session holds the comparisons.
        report: Destination path, or None when no report was asked for.
    """
    session = executor.compare
    if report is None or session is None:
        return
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(_payload(session), encoding="utf-8")


def _payload(session: Any) -> str:
    """Return a session's report as JSON text."""
    import json

    return json.dumps(session.payload(), indent=2)
