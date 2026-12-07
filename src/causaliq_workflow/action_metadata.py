"""Splitting the metadata an action returns into its blocks.

CausalIQ actions return an ``ActionMetadata`` mapping of ``parameters``,
``result`` and, when they measure their own execution, ``volatile``. A
legacy flat mapping is treated as the result block so third-party
providers keep working during the transition. This module is the single
implementation of that rule; the action registry and the workflow
provenance layer both use it.
"""

from typing import Any

__all__ = ["split_action_metadata"]


def split_action_metadata(
    raw_metadata: Any,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Split action metadata into parameters, results and volatile values.

    Args:
        raw_metadata: Metadata returned by an action, in version 2 or flat
            (legacy) form.

    Returns:
        Tuple of (parameters, result, volatile) dictionaries, all empty
        when the value is not a mapping. A flat mapping is a result, so
        its volatile block is empty.
    """
    if not isinstance(raw_metadata, dict):
        return {}, {}, {}
    parameters = raw_metadata.get("parameters")
    result = raw_metadata.get("result")
    if isinstance(parameters, dict) and isinstance(result, dict):
        return (
            dict(parameters),
            dict(result),
            _mapping(raw_metadata.get("volatile")),
        )
    return {}, dict(raw_metadata), {}


def _mapping(value: Any) -> dict[str, Any]:
    """Return a block as a dictionary, or an empty one if it is not one."""
    return dict(value) if isinstance(value, dict) else {}
