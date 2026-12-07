"""Unit tests for the compare-mode command-line helpers."""

import json
from pathlib import Path
from typing import Any

import click
import pytest

from causaliq_workflow.cli_compare import (
    COMPARE_FAILED_EXIT_CODE,
    NOTHING_COMPARED_MESSAGE,
    check_threads,
    close_session,
    compare_options,
    summarise,
    write_report,
)
from causaliq_workflow.compare.report import (
    Difference,
    OutputComparison,
    Verdict,
)


class _Session:
    """Stand-in for a compare session held by an executor."""

    def __init__(
        self,
        failed: bool = False,
        compared_nothing: bool = False,
    ) -> None:
        self.failed = failed
        self.compared_nothing = compared_nothing
        self.comparisons: list[Any] = []

    def summary(self) -> str:
        """Return the run summary line."""
        return "COMPARED 1 output: 1 different"

    def payload(self) -> dict[str, Any]:
        """Return the report payload."""
        return {
            "summary": self.summary(),
            "failed": self.failed,
            "outputs": [],
        }


class _Executor:
    """Stand-in for an executor that owns a compare session."""

    def __init__(
        self,
        session: _Session | None = None,
        close_error: str | None = None,
    ) -> None:
        self.compare = session
        self.close_error = close_error

    def close_compare(self) -> str | None:
        """Report whether a baseline artefact changed."""
        return self.close_error


# A parallel compare run is refused, with the reason named.
def test_compare_threads_are_refused() -> None:
    with pytest.raises(click.ClickException) as error:
        check_threads("compare", 2)

    assert "--threads=1" in str(error.value)


# A single-threaded compare run is allowed.
def test_single_thread_compare_is_allowed() -> None:
    check_threads("compare", 1)


# Parallelism is untouched in the other modes.
def test_other_modes_allow_threads() -> None:
    check_threads("run", 8)


# The session options carry what the command line described.
def test_compare_options_are_built(tmp_path: Path) -> None:
    options = compare_options(
        "compare", tmp_path / "base", tmp_path / "work", 6, True, True
    )

    assert options is not None
    assert options.baseline_root == str(tmp_path / "base")
    assert options.compare_dir == str(tmp_path / "work")
    assert options.policy.sf == 6
    assert options.policy.strict is True
    assert options.keep is True


# A run in another mode needs no options.
def test_compare_options_are_absent(tmp_path: Path) -> None:
    assert compare_options("run", None, None, 10, False, False) is None


# A difference sets the failing exit code and returns the summary.
def test_summarise_fails_on_a_difference() -> None:
    code, summary = summarise(_Executor(_Session(failed=True)))

    assert code == COMPARE_FAILED_EXIT_CODE
    assert summary.startswith("COMPARED")


# A differing output reports the fields that moved.
def test_summarise_lists_the_differences() -> None:
    session = _Session(failed=True)
    session.comparisons = [
        OutputComparison(
            "results/x.db",
            "cache",
            Verdict.DIFFERENT,
            [Difference("result.shd", 12, 13)],
        )
    ]

    code, text = summarise(_Executor(session))

    assert code == COMPARE_FAILED_EXIT_CODE
    assert "results/x.db: 1 difference" in text
    assert "result.shd: baseline 12, new 13" in text


# An output that was not comparable is left out of the detail.
def test_summarise_omits_matching_outputs() -> None:
    session = _Session(failed=False)
    session.comparisons = [
        OutputComparison("results/y.db", "cache", Verdict.IDENTICAL)
    ]

    code, text = summarise(_Executor(session))

    assert code == 0
    assert "results/y.db" not in text


# An identical run passes and still reports its summary.
def test_summarise_passes_when_identical() -> None:
    code, summary = summarise(_Executor(_Session(failed=False)))

    assert code == 0
    assert summary.startswith("COMPARED")


# A run with no session has nothing to report.
def test_summarise_without_a_session() -> None:
    assert summarise(_Executor()) == (0, "")


# A baseline that changed during the run fails it, with the reason.
def test_close_session_reports_a_change() -> None:
    executor = _Executor(close_error="baseline file changed: results/x.db")

    code, message = close_session(executor)

    assert code == 1
    assert "results/x.db" in message


# An unchanged baseline leaves the exit code alone.
def test_close_session_accepts_an_unchanged_baseline() -> None:
    assert close_session(_Executor()) == (0, "")


# A run in which nothing had a baseline is refused rather than passed.
def test_close_session_refuses_a_run_without_a_baseline() -> None:
    executor = _Executor(_Session(compared_nothing=True))

    code, message = close_session(executor)

    assert code == 1
    assert message == NOTHING_COMPARED_MESSAGE


# A run with some baselines is not refused for the ones it lacked.
def test_close_session_accepts_a_partial_baseline() -> None:
    executor = _Executor(_Session(compared_nothing=False))

    assert close_session(executor) == (0, "")


# The report is written as JSON when one was asked for.
def test_report_is_written(tmp_path: Path) -> None:
    report = tmp_path / "nested" / "compare.json"

    write_report(_Executor(_Session()), report)

    payload = json.loads(report.read_text(encoding="utf-8"))
    assert payload["failed"] is False
    assert payload["outputs"] == []


# No report is written when none was asked for.
def test_report_is_optional(tmp_path: Path) -> None:
    report = tmp_path / "compare.json"

    write_report(_Executor(_Session()), None)

    assert not report.exists()


# A run that did not compare writes no report.
def test_report_needs_a_session(tmp_path: Path) -> None:
    report = tmp_path / "compare.json"

    write_report(_Executor(), report)

    assert not report.exists()
