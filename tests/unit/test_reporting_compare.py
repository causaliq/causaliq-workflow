"""Unit tests for the compare-mode step counts and summary."""

from typing import Any

from causaliq_workflow.compare.report import OutputComparison, Verdict
from causaliq_workflow.reporting import count_results, format_summary


def _result(verdict: Verdict) -> dict[str, Any]:
    """Return one job result holding a compared step."""
    comparison = OutputComparison("results/x.db", "cache", verdict)
    return {
        "job": {"network": "asia"},
        "steps": {
            "check": {"status": "success", "comparison": comparison},
        },
    }


# A compared step is counted by its verdict, not as executed.
def test_compare_counts_follow_the_verdicts() -> None:
    results = [_result(Verdict.IDENTICAL), _result(Verdict.DIFFERENT)]

    counts = count_results(results, "compare")

    assert (counts.identical, counts.different) == (1, 1)
    assert counts.total == 2
    assert format_summary(counts, "compare") == "1 identical, 1 different"


# Every verdict has its own count in the summary.
def test_compare_summary_names_each_verdict() -> None:
    results = [
        _result(Verdict.NOT_COMPARABLE),
        _result(Verdict.NO_BASELINE),
        _result(Verdict.EXOGENOUS),
    ]

    counts = count_results(results, "compare")

    assert format_summary(counts, "compare") == (
        "1 not comparable, 1 without a baseline, 1 exogenous"
    )


# A compared step that produced no verdict is counted as executed.
def test_compare_without_a_verdict_counts_as_executed() -> None:
    results: list[dict[str, Any]] = [
        {"job": {}, "steps": {"check": {"status": "success"}}}
    ]

    counts = count_results(results, "compare")

    assert counts.executed == 1
    assert format_summary(counts, "compare") == "1 executed"


def _failed_result(verdict: Verdict | None) -> dict[str, Any]:
    """Return one job result holding a step whose action recorded an error."""
    step: dict[str, Any] = {"status": "error"}
    if verdict is not None:
        comparison = OutputComparison("results/x.db", "cache", verdict)
        step["comparison"] = comparison
    return {"job": {"network": "asia"}, "steps": {"check": step}}


# A step that recorded an error and matched the baseline is not a failure.
def test_a_matched_error_counts_as_identical() -> None:
    counts = count_results([_failed_result(Verdict.IDENTICAL)], "compare")

    assert (counts.identical, counts.identical_errors) == (1, 1)
    assert counts.failed == 0
    assert counts.total == 1


# The tally names the matched outputs whose action recorded an error.
def test_a_matched_error_is_named_in_the_summary() -> None:
    results = [_failed_result(Verdict.IDENTICAL), _result(Verdict.IDENTICAL)]

    counts = count_results(results, "compare")

    assert format_summary(counts, "compare") == (
        "2 identical (1 recording an error)"
    )


# A failed step that was never compared is still reported as failed.
def test_a_failed_step_without_a_verdict_is_reported_as_failed() -> None:
    counts = count_results([_failed_result(None)], "compare")

    assert counts.failed == 1
    assert counts.identical_errors == 0
    assert counts.errors == ["  check [network=asia]: failed"]


# A called workflow's step is counted by the verdict it carries by name.
def test_a_nested_verdict_name_is_counted() -> None:
    results: list[dict[str, Any]] = [
        {
            "job": {},
            "steps": {
                "Call child": {
                    "status": "success",
                    "workflow": "child.yml",
                    "steps": [
                        {
                            "name": "Child record",
                            "status": "error",
                            "verdict": "IDENTICAL",
                        }
                    ],
                }
            },
        }
    ]

    counts = count_results(results, "compare")

    assert (counts.identical, counts.identical_errors) == (1, 1)
