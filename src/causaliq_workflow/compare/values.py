"""Recursive value comparison with numeric tolerance.

Rules are uniform at every depth: a mapping is compared key by key, a
sequence element by element, and anything else by value. Every recorded
difference carries the path at which it was found, such as
``result.shd``, so a report names the field rather than the whole
output.

Real numbers are compared to a number of significant figures, which
absorbs the low-order drift a different BLAS build or R version can
introduce. Text is normalised first when a policy supplies a normaliser,
so a value recorded as a temporary path compares equal to the baseline's
own path: without that rule every cache entry of a compare run would
differ in ``parameters.output``.
"""

from dataclasses import asdict, dataclass, is_dataclass
from typing import Any, Callable

from causaliq_core.utils import values_same

from causaliq_workflow.compare.report import MISSING, Difference

__all__ = [
    "DEFAULT_SF",
    "ValuePolicy",
    "compare_values",
    "is_number",
    "scalars_same",
]

DEFAULT_SF = 10
"""Significant figures used when a policy specifies none."""

Normaliser = Callable[[str], str]
"""Rewrite applied to text before comparison."""


@dataclass(frozen=True)
class ValuePolicy:
    """Rules for comparing two values.

    Attributes:
        sf: Significant figures used to compare numbers.
        strict: Compare numbers exactly rather than to ``sf`` figures,
            and compare package versions rather than ignoring them.
        normalise_path: Rewrite applied to text before comparison, so a
            temporary path compares equal to the baseline path it
            shadows.
    """

    sf: int = DEFAULT_SF
    strict: bool = False
    normalise_path: Normaliser | None = None


def is_number(value: Any) -> bool:
    """Return True for a real number, excluding booleans.

    Args:
        value: Value to test.

    Returns:
        True when the value is an int or float rather than a bool.
    """
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def compare_values(
    baseline: Any,
    new: Any,
    policy: ValuePolicy | None = None,
    path: str = "",
) -> list[Difference]:
    """Return the differences between a baseline value and a new one.

    Args:
        baseline: Value written by the baseline run.
        new: Value produced by this run.
        policy: Comparison rules; the portable defaults when omitted.
        path: Display path of the value, empty at the root.

    Returns:
        Differences found, in tree order. An empty list means the two
        values compare equal under the policy.
    """
    found: list[Difference] = []
    _compare_into(baseline, new, path, policy or ValuePolicy(), found)
    return found


def scalars_same(left: Any, right: Any, policy: ValuePolicy) -> bool:
    """Return True when two non-container values compare equal.

    Args:
        left: Baseline value.
        right: Newly produced value.
        policy: Comparison rules.

    Returns:
        True when numbers agree to the policy's tolerance, or when
        anything else is equal.
    """
    if is_number(left) and is_number(right):
        if policy.strict:
            return float(left) == float(right)
        return values_same(left, right, sf=policy.sf)
    return bool(left == right)


def _compare_into(
    baseline: Any,
    new: Any,
    path: str,
    policy: ValuePolicy,
    found: list[Difference],
) -> None:
    """Append the differences found between two values at one path."""
    if isinstance(baseline, dict) and isinstance(new, dict):
        _compare_dicts(baseline, new, path, policy, found)
        return
    if _is_dataclass(baseline) and _is_dataclass(new):
        _compare_dicts(asdict(baseline), asdict(new), path, policy, found)
        return
    if _is_sequence(baseline) and _is_sequence(new):
        _compare_sequences(baseline, new, path, policy, found)
        return
    _compare_scalars(baseline, new, path, policy, found)


def _compare_dicts(
    baseline: dict[Any, Any],
    new: dict[Any, Any],
    path: str,
    policy: ValuePolicy,
    found: list[Difference],
) -> None:
    """Compare two mappings, reporting keys held by one side only."""
    for key in baseline:
        if key not in new:
            missing = Difference(_join(path, key), baseline[key], MISSING)
            found.append(missing)
    for key in new:
        if key not in baseline:
            extra = Difference(_join(path, key), MISSING, new[key])
            found.append(extra)
        else:
            _compare_entry(baseline, new, key, path, policy, found)


def _compare_entry(
    baseline: dict[Any, Any],
    new: dict[Any, Any],
    key: Any,
    path: str,
    policy: ValuePolicy,
    found: list[Difference],
) -> None:
    """Compare the value one key holds in two mappings."""
    _compare_into(baseline[key], new[key], _join(path, key), policy, found)


def _compare_sequences(
    baseline: list[Any] | tuple[Any, ...],
    new: list[Any] | tuple[Any, ...],
    path: str,
    policy: ValuePolicy,
    found: list[Difference],
) -> None:
    """Compare two sequences element by element."""
    if len(baseline) != len(new):
        found.append(
            Difference(_label(path), len(baseline), len(new), "length")
        )
    for index in range(min(len(baseline), len(new))):
        _compare_into(
            baseline[index],
            new[index],
            f"{path}[{index}]",
            policy,
            found,
        )


def _compare_scalars(
    baseline: Any,
    new: Any,
    path: str,
    policy: ValuePolicy,
    found: list[Difference],
) -> None:
    """Compare two non-container values, normalising text first."""
    left = _normalised(baseline, policy)
    right = _normalised(new, policy)
    if not scalars_same(left, right, policy):
        found.append(Difference(_label(path), left, right))


def _normalised(value: Any, policy: ValuePolicy) -> Any:
    """Return a text value rewritten by the policy's normaliser."""
    if isinstance(value, str) and policy.normalise_path is not None:
        return policy.normalise_path(value)
    return value


def _is_sequence(value: Any) -> bool:
    """Return True for a list or a tuple."""
    return isinstance(value, (list, tuple))


def _is_dataclass(value: Any) -> bool:
    """Return True for a dataclass instance rather than its class."""
    return is_dataclass(value) and not isinstance(value, type)


def _label(path: str) -> str:
    """Return a display path, naming the root when there is none."""
    return path or "<value>"


def _join(path: str, key: Any) -> str:
    """Return the display path of a mapping entry."""
    if not path:
        return str(key)
    return f"{path}.{key}"
