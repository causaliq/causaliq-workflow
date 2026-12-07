"""Unit tests for recursive value comparison."""

from dataclasses import dataclass
from typing import Any

from causaliq_workflow.compare.report import MISSING
from causaliq_workflow.compare.values import (
    ValuePolicy,
    compare_values,
    is_number,
    scalars_same,
)


@dataclass(frozen=True)
class _EdgeProbabilities:
    """Stand-in for the probability record a graph edge holds."""

    forward: float
    none: float


def _paths(differences: list[Any]) -> list[str]:
    """Return the paths of the differences found."""
    return [difference.path for difference in differences]


def _strip_temp(text: str) -> str:
    """Return a path with the temporary root removed."""
    return text.replace("/tmp/cq-1/", "")


# Booleans are flags, not numbers, whatever isinstance says.
def test_is_number_excludes_booleans() -> None:
    assert is_number(1) is True
    assert is_number(1.5) is True
    assert is_number(True) is False
    assert is_number("1") is False


# Equal values produce no differences.
def test_equal_values_have_no_differences() -> None:
    assert compare_values({"a": [1, 2]}, {"a": [1, 2]}) == []


# A number within the tolerance compares equal.
def test_numbers_compare_to_significant_figures() -> None:
    assert compare_values(1.0000000001, 1.0) == []


# A difference beyond the tolerance is reported with its path.
def test_numeric_drift_is_reported_with_path() -> None:
    differences = compare_values({"shd": 12}, {"shd": 13})

    assert _paths(differences) == ["shd"]
    assert differences[0].baseline == 12
    assert differences[0].new == 13


# The default profile absorbs drift that a stricter setting reports.
def test_higher_sf_catches_smaller_drift() -> None:
    assert compare_values(1.0004, 1.0006, ValuePolicy(sf=3)) == []
    assert compare_values(1.0004, 1.0006) != []


# Strict comparison refuses the tolerance that the default allows.
def test_strict_policy_compares_numbers_exactly() -> None:
    policy = ValuePolicy(strict=True)

    assert compare_values(0.1 + 0.2, 0.3, policy) != []


# Two NaNs compare equal, and a NaN and a number do not.
def test_nan_handling() -> None:
    nan = float("nan")

    assert compare_values(nan, nan) == []
    assert compare_values(nan, 1.0) != []


# Zero is only equal to zero, however small the other value is.
def test_zero_is_only_equal_to_zero() -> None:
    assert compare_values(0.0, 1e-12) != []
    assert compare_values(0, 0.0) == []


# A flag is compared with the flag's own value.
def test_flags_compare_exactly() -> None:
    assert compare_values(True, True) == []
    assert compare_values(True, False) != []


# Text is compared exactly, case included.
def test_text_compares_exactly() -> None:
    assert compare_values("abc", "abc") == []
    assert compare_values("abc", "ABC") != []


# None is a value rather than a missing key.
def test_none_differs_from_a_value() -> None:
    assert compare_values(None, 0) != []


# A key held by one side only is reported at its path.
def test_missing_and_extra_keys() -> None:
    differences = compare_values({"a": 1}, {"b": 2})

    assert _paths(differences) == ["a", "b"]
    assert differences[0].new is MISSING
    assert differences[1].baseline is MISSING


# Nested differences are named by their full path.
def test_nested_difference_path() -> None:
    baseline = {"result": {"shd": {"mean": 1.0}}}
    new = {"result": {"shd": {"mean": 2.0}}}

    assert _paths(compare_values(baseline, new)) == ["result.shd.mean"]


# A difference at the root is labelled rather than left blank.
def test_root_difference_is_labelled() -> None:
    assert _paths(compare_values(1, 2)) == ["<value>"]


# A mapping and a scalar are different whatever they hold.
def test_container_and_scalar_differ() -> None:
    assert _paths(compare_values({"a": 1}, 1)) == ["<value>"]


# Sequence length is a difference, and shared elements still compare.
def test_sequence_length_and_elements() -> None:
    differences = compare_values([1, 2], [1, 3, 4])

    assert _paths(differences) == ["<value>", "[1]"]
    assert differences[0].note == "length"


# A tuple and a list holding the same items compare equal.
def test_tuple_and_list_compare_equal() -> None:
    assert compare_values((1, 2), [1, 2]) == []


# Two integers are the same number however they are typed.
def test_scalars_same_compares_numbers() -> None:
    policy = ValuePolicy()

    assert scalars_same(1, 1.0, policy) is True
    assert scalars_same(1, 2, policy) is False


# A normaliser makes a temporary path compare equal to a baseline path.
def test_normaliser_compares_recorded_paths() -> None:
    policy = ValuePolicy(normalise_path=_strip_temp)
    baseline = {"parameters": {"output": "results/x.db"}}
    new = {"parameters": {"output": "/tmp/cq-1/results/x.db"}}

    assert compare_values(baseline, new, policy) == []


# Without a normaliser the recorded paths differ.
def test_recorded_paths_differ_without_normaliser() -> None:
    differences = compare_values("results/x.db", "/tmp/cq-1/results/x.db")

    assert _paths(differences) == ["<value>"]


# A dataclass is compared field by field, so numbers keep their tolerance.
def test_dataclass_fields_compare_with_tolerance() -> None:
    same = _EdgeProbabilities(0.50000000001, 0.5)
    assert compare_values(same, _EdgeProbabilities(0.5, 0.5)) == []


# A dataclass difference names the field that moved.
def test_dataclass_difference_names_the_field() -> None:
    differences = compare_values(
        _EdgeProbabilities(0.5, 0.5), _EdgeProbabilities(0.4, 0.5)
    )

    assert _paths(differences) == ["forward"]
