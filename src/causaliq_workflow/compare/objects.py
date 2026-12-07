"""Comparison of workflow cache entries, object by object.

A cache holds a single object type and every entry holds exactly one
object, so comparing two entries is a metadata comparison plus one object
comparison.

GraphML objects are decoded and compared structurally, with numeric
tolerance: a probability that drifted in its last digits is then reported
as the deviation it is, at the path of the edge it belongs to, rather
than as an opaque byte change. A probability cannot be compared by ``==``
because :meth:`PDG.__eq__ <causaliq_core.graph.PDG>` is exact.

An object whose format no comparator covers is never passed silently: the
result carries a reason and the caller reports the output as not
comparable. Trace objects are in that category by design, because a trace
is a legacy artefact whose equivalence is judged through the graphs it
produced, not through its own text.
"""

from __future__ import annotations

import json
from io import StringIO
from typing import TYPE_CHECKING, Any

from causaliq_core.graph.io import graphml, read_pdg

from causaliq_workflow.compare.metadata import compare_metadata
from causaliq_workflow.compare.report import (
    MISSING,
    ComparisonResult,
    Difference,
)
from causaliq_workflow.compare.values import ValuePolicy, compare_values

if TYPE_CHECKING:  # pragma: no cover
    from causaliq_workflow.cache.entry import CacheEntry, CacheObject

__all__ = ["GRAPHML_TYPES", "UNCOMPARED_TYPES", "compare_cache_entry"]

GRAPHML_TYPES = {
    "dag": "graph",
    "pdag": "graph",
    "sdg": "graph",
    "pdg": "pdg",
}
"""Object types stored as GraphML, and the decoder each one needs."""

_GRAPHML_FORMAT = "graphml"
_JSON_FORMAT = "json"

UNCOMPARED_TYPES = frozenset({"trace"})
"""Object types that are recorded but not compared."""

_TRACE_REASON = "traces are checked through the graphs they produced"


def compare_cache_entry(
    baseline: "CacheEntry",
    new: "CacheEntry",
    policy: ValuePolicy | None = None,
) -> ComparisonResult:
    """Compare two cache entries for the same matrix key.

    Args:
        baseline: Entry stored by the baseline run.
        new: Entry produced by this run.
        policy: Comparison rules; the portable defaults when omitted.

    Returns:
        The differences found, or the reason the objects could not be
        compared.
    """
    resolved = policy or ValuePolicy()
    objects = _compare_objects(baseline, new, resolved)
    if not objects.is_comparable:
        return objects
    found = compare_metadata(baseline.metadata, new.metadata, resolved)
    found.extend(objects.differences)
    return ComparisonResult(found)


def _compare_objects(
    baseline: "CacheEntry",
    new: "CacheEntry",
    policy: ValuePolicy,
) -> ComparisonResult:
    """Compare the objects two entries hold, type by type."""
    baseline_types = set(baseline.objects)
    new_types = set(new.objects)
    found: list[Difference] = []
    for obj_type in sorted(baseline_types - new_types):
        missing = baseline.objects[obj_type].format
        found.append(Difference(f"objects.{obj_type}", missing, MISSING))
    for obj_type in sorted(new_types - baseline_types):
        extra = new.objects[obj_type].format
        found.append(Difference(f"objects.{obj_type}", MISSING, extra))
    for obj_type in sorted(baseline_types & new_types):
        outcome = _compare_object(
            baseline.objects[obj_type],
            new.objects[obj_type],
            obj_type,
            policy,
        )
        if not outcome.is_comparable:
            return outcome
        found.extend(outcome.differences)
    return ComparisonResult(found)


def _compare_object(
    baseline: "CacheObject",
    new: "CacheObject",
    obj_type: str,
    policy: ValuePolicy,
) -> ComparisonResult:
    """Compare one typed object with the baseline's object of that type."""
    path = f"objects.{obj_type}"
    if baseline.format != new.format:
        changed = Difference(f"{path}.format", baseline.format, new.format)
        return ComparisonResult([changed])
    outcome = _compare_content(baseline, new, obj_type, path, policy)
    if not policy.strict or not outcome.is_comparable:
        return outcome
    if baseline.action == new.action:
        return outcome
    header = Difference(f"{path}.action", baseline.action, new.action)
    return ComparisonResult([header, *outcome.differences])


def _compare_content(
    baseline: "CacheObject",
    new: "CacheObject",
    obj_type: str,
    path: str,
    policy: ValuePolicy,
) -> ComparisonResult:
    """Compare two objects of the same format by their content."""
    if obj_type in UNCOMPARED_TYPES:
        return ComparisonResult([], reason=_TRACE_REASON)
    if baseline.format == _JSON_FORMAT:
        return _compare_json(baseline.content, new.content, path, policy)
    if _is_empty(baseline):
        return ComparisonResult([])
    decoder = GRAPHML_TYPES.get(obj_type)
    if baseline.format != _GRAPHML_FORMAT or decoder is None:
        return ComparisonResult(
            [], reason=f"no comparator for '{baseline.format}' objects"
        )
    return _compare_graphml(
        baseline.content, new.content, decoder, path, policy
    )


def _compare_json(
    baseline: Any,
    new: Any,
    path: str,
    policy: ValuePolicy,
) -> ComparisonResult:
    """Compare two JSON documents, or two values already parsed."""
    try:
        left = _parsed_json(baseline)
        right = _parsed_json(new)
    except (TypeError, ValueError):
        return ComparisonResult([], reason="object content is not JSON")
    return ComparisonResult(compare_values(left, right, policy, path))


def _parsed_json(content: Any) -> Any:
    """Return JSON text parsed, or a value that is already a document."""
    if isinstance(content, (str, bytes, bytearray)):
        return json.loads(content)
    return content


def _compare_graphml(
    baseline: Any,
    new: Any,
    decoder: str,
    path: str,
    policy: ValuePolicy,
) -> ComparisonResult:
    """Decode two GraphML documents and compare the graphs."""
    try:
        left = _decoded_graph(baseline, decoder)
        right = _decoded_graph(new, decoder)
    except Exception:
        return ComparisonResult([], reason="object content is not GraphML")
    return ComparisonResult(_graph_differences(left, right, path, policy))


def _decoded_graph(content: Any, decoder: str) -> Any:
    """Return the graph a GraphML document describes.

    The graph-flavour readers accept a file-like object, so a cached
    document is decoded in memory rather than through a temporary file.
    """
    text = content if isinstance(content, str) else str(content)
    if decoder == "pdg":
        return read_pdg(StringIO(text))
    return graphml.read(StringIO(text))


def _graph_differences(
    baseline: Any,
    new: Any,
    path: str,
    policy: ValuePolicy,
) -> list[Difference]:
    """Return the differences between two decoded graphs.

    Node order and edge probabilities are compared field by field, so the
    report names the edge that moved instead of the whole object. The
    graphs' own equality is deliberately not used as the fast path: it is
    exact on floats, so a drift below the comparison's tolerance would be
    reported as a difference.
    """
    found: list[Difference] = []
    for attribute in ("nodes", "edges"):
        found.extend(
            compare_values(
                getattr(baseline, attribute, None),
                getattr(new, attribute, None),
                policy,
                f"{path}.{attribute}",
            )
        )
    return found


def _is_empty(obj: "CacheObject") -> bool:
    """Return True for the empty placeholder of a failure entry."""
    from causaliq_workflow.cache.entry import EMPTY_FORMAT

    return obj.format == EMPTY_FORMAT
