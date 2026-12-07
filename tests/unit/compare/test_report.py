"""Unit tests for comparison verdicts, differences and payloads."""

import json
from typing import Any

from causaliq_workflow.compare.report import (
    MISSING,
    ComparisonResult,
    Difference,
    OutputComparison,
    Verdict,
    count_verdicts,
    format_summary_line,
    numeric_delta,
)


def _comparison(
    verdict: Verdict,
    *differences: Difference,
    detail: str = "",
) -> OutputComparison:
    """Return the comparison of one output holding the differences."""
    return OutputComparison(
        "results/x.db", "cache", verdict, list(differences), detail
    )


def _drift(
    baseline: Any = 12,
    new: Any = 13,
    path: str = "result.shd",
) -> Difference:
    """Return a difference between two values."""
    return Difference(path, baseline, new)


# A difference names its path and both values.
def test_difference_format() -> None:
    assert _drift().format() == "result.shd: baseline 12, new 13"


# A missing side is shown as a placeholder rather than as None.
def test_difference_format_shows_a_missing_side() -> None:
    difference = Difference("result.shd", MISSING, 13)

    assert difference.format() == ("result.shd: baseline <missing>, new 13")


# A long value is shortened so one report line stays readable.
def test_difference_format_shortens_long_values() -> None:
    line = Difference("result.text", "a" * 100, "b").format(limit=20)

    assert "'aaaaaaaaaaaaaaaa..." in line


# A note explains a difference that is not a value change.
def test_difference_format_includes_the_note() -> None:
    difference = Difference("result.items", 2, 3, "length")

    assert difference.format().endswith("(length)")


# Numbers report a signed delta; anything else reports none.
def test_numeric_delta() -> None:
    assert numeric_delta(12, 13) == 1.0
    assert numeric_delta(13, 12) == -1.0
    assert numeric_delta(True, False) is None
    assert numeric_delta("1", 2) is None


# A comparison without numeric differences reports no deviation.
def test_max_deviation_without_numbers() -> None:
    comparison = _comparison(Verdict.DIFFERENT, _drift("a", "b"))

    assert comparison.max_deviation is None


# The deviation is the largest absolute numeric difference.
def test_max_deviation_is_the_largest() -> None:
    comparison = _comparison(Verdict.DIFFERENT, _drift(1, 1.5), _drift(10, 6))

    assert comparison.max_deviation == 4.0


# An identical output is reported without a count.
def test_summary_of_an_identical_output() -> None:
    comparison = _comparison(Verdict.IDENTICAL)

    assert comparison.summary() == "results/x.db: identical"


# A differing output reports its count and the largest deviation.
def test_summary_of_a_different_output() -> None:
    comparison = _comparison(Verdict.DIFFERENT, _drift(0.5, 0.4))

    assert comparison.summary() == (
        "results/x.db: 1 difference (maximum deviation 0.1)"
    )


# A difference with no numbers reports the count alone.
def test_summary_without_a_deviation() -> None:
    comparison = _comparison(Verdict.DIFFERENT, _drift("a", "b"))

    assert comparison.summary() == "results/x.db: 1 difference"


# An output that could not be compared says why.
def test_summary_of_a_not_comparable_output() -> None:
    comparison = _comparison(Verdict.NOT_COMPARABLE, detail="binary image")

    assert comparison.summary() == (
        "results/x.db: not comparable (binary image)"
    )


# A verdict without a reason is reported plainly.
def test_summary_without_a_detail() -> None:
    comparison = _comparison(Verdict.NO_BASELINE)

    assert comparison.summary() == "results/x.db: no baseline"


# Difference lines are capped and the remainder is counted.
def test_detail_lines_cap_the_list() -> None:
    comparison = _comparison(
        Verdict.DIFFERENT, *[_drift(1, index) for index in range(8)]
    )

    lines = comparison.detail_lines(limit=3)

    assert len(lines) == 4
    assert lines[-1] == "  ... and 5 more"


# A short list of differences is reported in full.
def test_detail_lines_below_the_cap() -> None:
    comparison = _comparison(Verdict.DIFFERENT, _drift())

    assert comparison.detail_lines() == ["  result.shd: baseline 12, new 13"]


# The payload holds the verdict, its count, its reason and its lines.
def test_payload_is_json_serialisable() -> None:
    comparison = _comparison(
        Verdict.DIFFERENT,
        Difference("result.meta", (1, 2), {(1, 2): ["x"]}),
        detail="fields differ",
    )

    payload = json.loads(json.dumps(comparison.to_payload()))

    assert payload["verdict"] == "DIFFERENT"
    assert payload["difference_count"] == 1
    assert payload["detail"] == "fields differ"
    assert payload["differences"][0]["baseline"] == [1, 2]
    assert payload["differences"][0]["new"] == {"(1, 2)": ["x"]}


# Payload values that JSON cannot hold are rendered as text.
def test_payload_renders_other_values_as_text() -> None:
    comparison = _comparison(
        Verdict.DIFFERENT, Difference("result.meta", MISSING, None)
    )

    payload = comparison.to_payload()

    assert payload["differences"][0]["baseline"] == "<missing>"
    assert payload["differences"][0]["new"] is None


# The payload keeps only the requested number of differences.
def test_payload_limits_the_differences() -> None:
    comparison = _comparison(
        Verdict.DIFFERENT, *[_drift(1, index) for index in range(4)]
    )

    payload = comparison.to_payload(limit=2)

    assert len(payload["differences"]) == 2
    assert payload["difference_count"] == 4


# Verdicts are counted, and absent verdicts are not reported.
def test_count_verdicts() -> None:
    comparisons = [
        _comparison(Verdict.IDENTICAL),
        _comparison(Verdict.IDENTICAL),
        _comparison(Verdict.DIFFERENT),
    ]

    assert count_verdicts(comparisons) == {
        Verdict.IDENTICAL: 2,
        Verdict.DIFFERENT: 1,
    }


# A run that compared nothing says so rather than reporting a total.
def test_summary_line_without_comparisons() -> None:
    assert format_summary_line([]) == "no outputs compared"


# A single output is reported in the singular.
def test_summary_line_for_one_output() -> None:
    comparisons = [_comparison(Verdict.IDENTICAL)]

    assert format_summary_line(comparisons) == (
        "COMPARED 1 output: 1 identical"
    )


# Verdicts are counted in a fixed order in the run summary.
def test_summary_line_counts_each_verdict() -> None:
    comparisons = [
        _comparison(Verdict.IDENTICAL),
        _comparison(Verdict.IDENTICAL),
        _comparison(Verdict.NOT_COMPARABLE),
    ]

    assert format_summary_line(comparisons) == (
        "COMPARED 3 outputs: 2 identical, 1 not comparable"
    )


# Only a difference fails a compare run.
def test_only_different_is_a_failure() -> None:
    assert Verdict.DIFFERENT.is_failure is True
    assert Verdict.IDENTICAL.is_failure is False
    assert Verdict.NOT_COMPARABLE.is_failure is False
    assert Verdict.NO_BASELINE.is_failure is False
    assert Verdict.EXOGENOUS.is_failure is False


# A comparator result is comparable until it carries a reason.
def test_comparison_result_reports_comparability() -> None:
    assert ComparisonResult().is_comparable is True
    assert ComparisonResult(reason="binary image").is_comparable is False


# A comparator result keeps the differences it found.
def test_comparison_result_holds_differences() -> None:
    difference = _drift()

    assert ComparisonResult([difference]).differences == [difference]
