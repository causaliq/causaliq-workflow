"""Unit tests for cache entry comparison."""

from io import StringIO
from typing import Any

from causaliq_core.graph import PDG, EdgeProbabilities
from causaliq_core.graph.io import write_pdg

from causaliq_workflow.cache.entry import CacheEntry
from causaliq_workflow.compare.objects import (
    UNCOMPARED_TYPES,
    compare_cache_entry,
)
from causaliq_workflow.compare.values import ValuePolicy


def _pdg_graphml(forward: float = 0.7) -> str:
    """Return a two-node PDG written as GraphML."""
    probabilities = EdgeProbabilities(forward=forward, none=1.0 - forward)
    graph = PDG(["A", "B"], {("A", "B"): probabilities})
    buffer = StringIO()
    write_pdg(graph, buffer)
    return buffer.getvalue()


def _entry(
    content: Any,
    obj_type: str = "pdg",
    fmt: str = "graphml",
    action: str = "create",
    metadata: dict[str, Any] | None = None,
) -> CacheEntry:
    """Return a cache entry holding one object."""
    entry = CacheEntry(metadata=dict(metadata or {}))
    entry.add_object(obj_type, fmt, content, action)
    return entry


def _paths(differences: list[Any]) -> list[str]:
    """Return the paths of the differences found."""
    return [difference.path for difference in differences]


# Two runs that produced the same graph are identical.
def test_identical_graphs_compare_equal() -> None:
    baseline = _entry(_pdg_graphml())
    new = _entry(_pdg_graphml())

    result = compare_cache_entry(baseline, new)

    assert result.is_comparable is True
    assert result.differences == []


# A moved probability is reported at the edge field that moved.
def test_probability_drift_is_reported_per_field() -> None:
    baseline = _entry(_pdg_graphml(0.7))
    new = _entry(_pdg_graphml(0.6))

    differences = compare_cache_entry(baseline, new).differences

    assert differences
    assert any("edges" in path for path in _paths(differences))


# Drift below the comparison's tolerance is not a difference.
def test_probability_drift_within_tolerance_is_identical() -> None:
    baseline = _entry(_pdg_graphml(0.7))
    new = _entry(_pdg_graphml(0.7 + 1e-12))

    assert compare_cache_entry(baseline, new).differences == []


# A changed result field is reported at its metadata path.
def test_metadata_difference_is_reported() -> None:
    baseline = _entry(_pdg_graphml(), metadata={"result": {"shd": 12}})
    new = _entry(_pdg_graphml(), metadata={"result": {"shd": 13}})

    differences = compare_cache_entry(baseline, new).differences

    assert _paths(differences) == ["result.shd"]


# Recorded timings alone do not make two entries different.
def test_metadata_timings_are_ignored() -> None:
    baseline = _entry(_pdg_graphml(), metadata={"provenance": {"elapsed": 1}})
    new = _entry(_pdg_graphml(), metadata={"provenance": {"elapsed": 2}})

    assert compare_cache_entry(baseline, new).differences == []


# A JSON object is compared with the same tolerance as any other value.
def test_json_object_compares_with_tolerance() -> None:
    baseline = _entry('{"f1": 0.50000000001}', "metrics", "json")
    new = _entry('{"f1": 0.5}', "metrics", "json")

    assert compare_cache_entry(baseline, new).differences == []


# A JSON difference is named by the object and the field.
def test_json_difference_names_its_field() -> None:
    baseline = _entry('{"f1": 0.4}', "metrics", "json")
    new = _entry('{"f1": 0.5}', "metrics", "json")

    differences = compare_cache_entry(baseline, new).differences

    assert _paths(differences) == ["objects.metrics.f1"]


# Content that is not JSON is reported rather than compared as text.
def test_invalid_json_is_not_comparable() -> None:
    result = compare_cache_entry(
        _entry("{", "metrics", "json"), _entry("{", "metrics", "json")
    )

    assert result.is_comparable is False
    assert result.reason == "object content is not JSON"


# Content that is not GraphML is reported rather than parsed loosely.
def test_invalid_graphml_is_not_comparable() -> None:
    result = compare_cache_entry(_entry("not xml"), _entry("not xml"))

    assert result.is_comparable is False
    assert result.reason == "object content is not GraphML"


# A format with no comparator is reported, never passed silently.
def test_unknown_format_is_not_comparable() -> None:
    result = compare_cache_entry(
        _entry("a,b", "metrics", "csv"), _entry("a,b", "metrics", "csv")
    )

    assert result.reason == "no comparator for 'csv' objects"


# A trace is a legacy artefact, so it is recorded but not compared.
def test_trace_objects_are_not_compared() -> None:
    baseline = _entry('{"steps": [1]}', "trace", "json")
    new = _entry('{"steps": [2]}', "trace", "json")

    result = compare_cache_entry(baseline, new)

    assert UNCOMPARED_TYPES == {"trace"}
    assert result.is_comparable is False
    assert result.reason.startswith("traces are checked")


# A failure entry holds no object, so two failures compare equal.
def test_failure_entries_compare_equal() -> None:
    baseline = _entry(None, "pdg", "empty")
    new = _entry(None, "pdg", "empty")

    assert compare_cache_entry(baseline, new).differences == []


# An object type held by one side only is reported.
def test_object_type_change_is_reported() -> None:
    baseline = _entry('{"a": 1}', "metrics", "json")
    new = _entry(_pdg_graphml(), "pdg")

    differences = compare_cache_entry(baseline, new).differences

    assert _paths(differences) == ["objects.metrics", "objects.pdg"]


# A change of serialisation format is reported before the content.
def test_format_change_is_reported() -> None:
    baseline = _entry('{"a": 1}', "metrics", "json")
    new = _entry("a,b", "metrics", "csv")

    differences = compare_cache_entry(baseline, new).differences

    assert _paths(differences) == ["objects.metrics.format"]


# The action that wrote an entry matters only to a strict comparison.
def test_strict_policy_compares_the_action() -> None:
    baseline = _entry('{"a": 1}', "metrics", "json", action="old")
    new = _entry('{"a": 1}', "metrics", "json", action="new")

    portable = compare_cache_entry(baseline, new)
    strict = compare_cache_entry(baseline, new, ValuePolicy(strict=True))

    assert portable.differences == []
    assert _paths(strict.differences) == ["objects.metrics.action"]


# A strict comparison of entries from the same action finds nothing.
def test_strict_policy_accepts_the_same_action() -> None:
    baseline = _entry('{"a": 1}', "metrics", "json", action="same")
    new = _entry('{"a": 1}', "metrics", "json", action="same")

    result = compare_cache_entry(baseline, new, ValuePolicy(strict=True))

    assert result.differences == []


# Content already parsed is compared without being re-encoded.
def test_parsed_json_content_is_compared() -> None:
    baseline = _entry({"f1": 0.5}, "metrics", "json")
    new = _entry({"f1": 0.6}, "metrics", "json")

    differences = compare_cache_entry(baseline, new).differences

    assert _paths(differences) == ["objects.metrics.f1"]


# A graph flavour other than PDG is decoded by the graph reader.
def test_graph_flavour_types_are_decoded() -> None:
    content = _pdg_graphml()

    result = compare_cache_entry(
        _entry(content, "dag"), _entry(content, "dag")
    )

    assert result.is_comparable is True
    assert result.differences == []
