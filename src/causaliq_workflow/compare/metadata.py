"""Volatility policy for version 2 cache metadata.

Two entries written by the same action with the same inputs still differ
in their provenance: when the action started, how long it took, and the
machine it ran on. Comparing those fields would fail every compare run,
so this module decides by explicit rule, never by heuristic, which
metadata fields a comparison ignores.

An action that measures its own execution declares the measurement in the
``volatile`` block. Two rules follow from that declaration:

- the block itself is ignored, so two runs whose clocks differ still
  compare identical;
- a key inside ``result`` is ignored when **either** entry's ``volatile``
  block names it. An archived entry holds ``result.timestamp`` and has no
  ``volatile`` block; the entry this run writes holds
  ``volatile.timestamp`` instead. Under the rule the baseline's key is
  suppressed because the new entry declares it, so moving a field into
  ``volatile`` is invisible to the comparison and needs no baseline
  regeneration.

The rule is symmetric, so argument order cannot matter. Its residual
risk is explicit and inspectable: an action could silence a genuine data
field by naming it in ``volatile``. That is an authoring decision made in
the open, in the same entry as the value, which is where it belongs.

:data:`VOLATILE_KEYS` is a bridge for actions that have not migrated yet,
and it goes once every action declares its own measurements. An
unclassified ``result`` key is a policy hole rather than a fact of life,
so :func:`unknown_result_keys` lets a census test fail the build when an
action starts recording a field nobody has classified.

The envelope contract says a parameter that does not apply is absent,
never ``null``. An action that starts recording an optional parameter
writes ``null`` where an older entry has no key at all, so a comparison
drops null parameters before comparing: the two spellings state the same
thing. Only ``parameters`` is normalised this way, because a null
*result* field is a value known to be empty rather than an absent one.
"""

from dataclasses import replace
from typing import Any

from causaliq_workflow.compare.report import Difference
from causaliq_workflow.compare.values import ValuePolicy, compare_values

__all__ = [
    "DATA_KEYS",
    "VOLATILE_BLOCK",
    "VOLATILE_KEYS",
    "VERSION_KEYS",
    "compare_metadata",
    "declared_volatile_keys",
    "ignored_keys",
    "prune",
    "unknown_result_keys",
]

VOLATILE_BLOCK = "volatile"
"""Envelope block holding values about how an execution went."""

VOLATILE_KEYS = frozenset(
    {
        "started",
        "elapsed",
        "environment",
        "elapsed_algorithm",
        "data_load_seconds",
        "timestamp",
    }
)
"""Fields recording when an action ran, how long it took, or where.

``timestamp`` is what the analysis actions record in their result block
as the moment the graph or table was produced, so it is as volatile as
the provenance clock it duplicates. The list is a bridge: it goes once
every action declares its own measurements in ``volatile``.
"""

VERSION_KEYS = frozenset({"provider_version", "workflow_version"})
"""Fields that change with every package upgrade."""

DATA_KEYS = frozenset(
    {
        "action",
        "provider",
        "status",
        "graph_type",
        "variable_order",
        "error",
        "planned_outputs",
        "outputs",
    }
)
"""Fields whose value is part of what the run produced."""

_CLASSIFIED_KEYS = DATA_KEYS | VOLATILE_KEYS | VERSION_KEYS
"""Every metadata field name that a rule covers."""

_CLASSIFIED_BLOCKS = ("provenance", "result")
"""Blocks written by our own actions, so their vocabulary is closed."""

_UNCLASSIFIED = "unclassified field"


def ignored_keys(policy: ValuePolicy | None = None) -> frozenset[str]:
    """Return the metadata keys a comparison ignores.

    Package versions are ignored under the portable profile, because
    they differ after every upgrade, and compared under ``strict``,
    where the environment is pinned.

    Args:
        policy: Comparison rules; the portable defaults when omitted.

    Returns:
        Key names to drop from both sides before comparing.
    """
    resolved = policy or ValuePolicy()
    if resolved.strict:
        return VOLATILE_KEYS
    return VOLATILE_KEYS | VERSION_KEYS


def prune(value: Any, ignored: frozenset[str]) -> Any:
    """Return a copy of a metadata value without the ignored keys.

    Args:
        value: Metadata value to copy.
        ignored: Key names to drop wherever they occur.

    Returns:
        The pruned value, with lists and mappings copied so the caller's
        data is never modified.
    """
    if isinstance(value, dict):
        return {
            key: prune(item, ignored)
            for key, item in value.items()
            if key not in ignored
        }
    if isinstance(value, list):
        return [prune(item, ignored) for item in value]
    return value


def _without_volatile(metadata: dict[str, Any]) -> dict[str, Any]:
    """Return an envelope without its volatile block.

    Only the top-level block is removed, not every key of that name, so a
    workflow parameter that happens to be called ``volatile`` is still
    compared rather than silently ignored.
    """
    return {
        key: value for key, value in metadata.items() if key != VOLATILE_BLOCK
    }


def _comparable_envelope(metadata: dict[str, Any]) -> dict[str, Any]:
    """Return an envelope in the form a comparison compares.

    The volatile block is dropped, and a parameter recorded as ``null`` is
    dropped too: the envelope contract says a parameter that does not apply
    is absent, never ``null``, so the two spellings state the same thing.
    An action that starts recording an optional parameter writes ``null``
    where older entries have no key at all, and that is not a change in
    what the run used. Only ``parameters`` is normalised: a null *result*
    field is a value known to be empty, which is a different statement
    from an absent one.
    """
    parameters = metadata.get("parameters")
    if not isinstance(parameters, dict):
        return _without_volatile(metadata)
    return {
        **_without_volatile(metadata),
        "parameters": _without_nulls(parameters),
    }


def _without_nulls(value: Any) -> Any:
    """Return a parameter value with null-valued entries removed."""
    if isinstance(value, dict):
        return {
            key: _without_nulls(item)
            for key, item in value.items()
            if item is not None
        }
    if isinstance(value, list):
        return [_without_nulls(item) for item in value]
    return value


def declared_volatile_keys(
    baseline: dict[str, Any],
    new: dict[str, Any],
) -> frozenset[str]:
    """Return the field names either entry declares volatile.

    The union is deliberate: an archived entry holds the value in
    ``result`` and declares nothing, so only the new entry's declaration
    can suppress it. Reading both sides also makes the rule symmetric, so
    the order of the arguments cannot change the verdict.

    Args:
        baseline: Metadata stored with the baseline entry.
        new: Metadata produced by this run.

    Returns:
        Key names found anywhere below either ``volatile`` block.
    """
    names: set[str] = set()
    for metadata in (baseline, new):
        block = metadata.get(VOLATILE_BLOCK)
        if isinstance(block, dict):
            names.update(_walk_keys(block))
    return frozenset(names)


def compare_metadata(
    baseline: dict[str, Any],
    new: dict[str, Any],
    policy: ValuePolicy | None = None,
) -> list[Difference]:
    """Return the differences between two metadata envelopes.

    Args:
        baseline: Metadata stored with the baseline entry.
        new: Metadata produced by this run.
        policy: Comparison rules; the portable defaults when omitted.

    Returns:
        Differences found, with volatile fields and null parameters
        already removed.
    """
    resolved = policy or ValuePolicy()
    ignored = ignored_keys(resolved) | declared_volatile_keys(baseline, new)
    found = compare_values(
        prune(_comparable_envelope(baseline), ignored),
        prune(_comparable_envelope(new), ignored),
        resolved,
    )
    return [_noted(difference) for difference in found]


def _noted(difference: Difference) -> Difference:
    """Return a difference that flags a field no rule classifies.

    A difference on an unclassified field is still a difference, but the
    reader needs to know that the policy has not judged it: it may be data
    that genuinely changed, or a volatile field nobody has classified yet.

    Args:
        difference: Difference found while comparing metadata.

    Returns:
        The difference, with an ``unclassified field`` note when its field
        is not covered by a rule. A parameter is chosen by the workflow,
        so it has no closed vocabulary and is never marked.
    """
    block, _, rest = difference.path.partition(".")
    if block not in _CLASSIFIED_BLOCKS:
        return difference
    if rest.rsplit(".", 1)[-1] in _CLASSIFIED_KEYS:
        return difference
    if not difference.note:
        return replace(difference, note=_UNCLASSIFIED)
    return replace(difference, note=f"{difference.note}; {_UNCLASSIFIED}")


def unknown_result_keys(
    metadata: dict[str, Any],
    known: frozenset[str] = DATA_KEYS,
) -> set[str]:
    """Return ``result`` key names that no classification rule covers.

    Only the result block is inspected. A parameter name is chosen by
    whoever writes the workflow, so it has no closed vocabulary to
    census, whereas the result block is written by our own actions. A
    name the envelope declares in its own ``volatile`` block is not a
    hole: its producer has just classified it.

    Args:
        metadata: Metadata envelope to inspect.
        known: Data key names the policy already classifies.

    Returns:
        Unclassified key names found anywhere below ``result``.
    """
    result = metadata.get("result")
    if not isinstance(result, dict):
        return set()
    declared = declared_volatile_keys(metadata, metadata)
    return _walk_keys(result) - known - VOLATILE_KEYS - VERSION_KEYS - declared


def _walk_keys(value: Any) -> set[str]:
    """Return every key name found below a metadata value."""
    if isinstance(value, dict):
        keys = set(value)
        for item in value.values():
            keys.update(_walk_keys(item))
        return keys
    if isinstance(value, list):
        found: set[str] = set()
        for item in value:
            found.update(_walk_keys(item))
        return found
    return set()
