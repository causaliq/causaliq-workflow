"""Unit tests for the metadata volatility policy."""

from typing import Any

import pytest
from causaliq_core.metadata import PROVENANCE_KEYS

from causaliq_workflow.compare.metadata import (
    DATA_KEYS,
    VERSION_KEYS,
    VOLATILE_KEYS,
    compare_metadata,
    declared_volatile_keys,
    ignored_keys,
    prune,
    unknown_result_keys,
)
from causaliq_workflow.compare.values import ValuePolicy


def _envelope(**result: Any) -> dict[str, Any]:
    """Return a metadata envelope holding the given result fields."""
    return {
        "provenance": {},
        "parameters": {},
        "result": dict(result),
        "history": {},
    }


def _declares(**volatile: Any) -> dict[str, Any]:
    """Return an envelope declaring the given volatile fields."""
    return {
        "provenance": {},
        "parameters": {},
        "result": {},
        "volatile": dict(volatile),
        "history": {},
    }


def _version_envelope(version: str) -> dict[str, Any]:
    """Return an envelope recording a provider version."""
    return {"provenance": {"provider_version": version}}


# Every provenance field the envelope defines is classified by a rule.
def test_every_provenance_key_is_classified() -> None:
    classified = DATA_KEYS | VOLATILE_KEYS | VERSION_KEYS

    assert set(PROVENANCE_KEYS) <= classified


# The portable profile ignores versions as well as timings.
def test_ignored_keys_follow_the_profile() -> None:
    assert ignored_keys() == VOLATILE_KEYS | VERSION_KEYS
    assert ignored_keys(ValuePolicy(strict=True)) == VOLATILE_KEYS


# A volatile field is ignored wherever it appears.
@pytest.mark.parametrize("key", sorted(VOLATILE_KEYS))
def test_volatile_keys_are_ignored_at_any_depth(key: str) -> None:
    baseline = {"result": {"nested": {key: 1}}}
    new = {"result": {"nested": {key: 2}}}

    assert compare_metadata(baseline, new) == []


# A package upgrade alone does not make an entry different.
def test_versions_are_ignored_by_default() -> None:
    baseline = _version_envelope("1.0.0")
    new = _version_envelope("2.0.0")

    assert compare_metadata(baseline, new) == []


# A strict comparison inside a pinned environment sees the upgrade.
def test_strict_policy_compares_versions() -> None:
    baseline = _version_envelope("1.0.0")
    new = _version_envelope("2.0.0")

    assert compare_metadata(baseline, new, ValuePolicy(strict=True))


# A result field that records an outcome is compared.
def test_result_data_is_compared() -> None:
    baseline = _envelope(status="ok")
    new = _envelope(status="timeout")

    assert compare_metadata(baseline, new)


# Timings recorded inside the result block are ignored.
def test_timings_inside_result_are_ignored() -> None:
    baseline = _envelope(elapsed_algorithm=1.0, status="ok")
    new = _envelope(elapsed_algorithm=2.0, status="ok")

    assert compare_metadata(baseline, new) == []


# The timestamp an analysis action records is not a result.
def test_result_timestamp_is_ignored() -> None:
    baseline = _envelope(timestamp="2026-11-18T18:19:14.911926+00:00")
    new = _envelope(timestamp="2026-12-08T17:56:24.634173+00:00")

    assert compare_metadata(baseline, new) == []


# A result field no rule classifies is marked for the reader.
def test_unclassified_result_field_is_marked() -> None:
    differences = compare_metadata(_envelope(mystery=1), _envelope(mystery=2))

    assert differences[0].note == "unclassified field"


# A classified field is reported without the unclassified note.
def test_classified_result_field_is_not_marked() -> None:
    differences = compare_metadata(
        _envelope(status="ok"), _envelope(status="timeout")
    )

    assert differences[0].note == ""


# A parameter is chosen by the workflow, so it is never marked.
def test_parameter_difference_is_not_marked() -> None:
    baseline = {"parameters": {"alpha": 1}}
    new = {"parameters": {"alpha": 2}}

    assert compare_metadata(baseline, new)[0].note == ""


# A marked difference keeps the note it already carried.
def test_marked_difference_keeps_its_note() -> None:
    differences = compare_metadata(
        _envelope(items=[1]), _envelope(items=[1, 2])
    )

    assert differences[0].note == "length; unclassified field"


# A result key that no rule covers is reported by the census.
def test_census_reports_unclassified_result_keys() -> None:
    assert unknown_result_keys(_envelope(status="ok", mystery=1)) == {
        "mystery"
    }


# Nested result structures are walked, not just their top level.
def test_census_walks_nested_results() -> None:
    metadata = _envelope(planned_outputs=[{"mystery": 1}, 2])

    assert unknown_result_keys(metadata) == {"mystery"}


# A parameter name is chosen by the workflow, so it is not censused.
def test_census_ignores_parameters() -> None:
    metadata = {"result": {"status": "ok"}, "parameters": {"mystery": 1}}

    assert unknown_result_keys(metadata) == set()


# An envelope without a result block has nothing to census.
def test_census_without_a_result_block() -> None:
    assert unknown_result_keys({"parameters": {}}) == set()


# Pruning drops keys from mappings and from the mappings inside lists.
def test_prune_drops_ignored_keys() -> None:
    value = {"keep": 1, "started": 2, "items": [{"elapsed": 3, "keep": 4}]}
    ignored = frozenset({"started", "elapsed"})

    assert prune(value, ignored) == {"keep": 1, "items": [{"keep": 4}]}


# Pruning leaves a value that holds no keys alone.
def test_prune_leaves_scalars_alone() -> None:
    assert prune(5, frozenset({"elapsed"})) == 5


# Pruning copies, so the caller's metadata is never modified.
def test_prune_does_not_modify_the_source() -> None:
    value = {"started": 1}

    prune(value, frozenset({"started"}))

    assert value == {"started": 1}


# A value inside a declared volatile block is never a difference.
def test_a_declared_volatile_value_is_ignored() -> None:
    baseline = _declares(run_id="baseline-run")
    new = _declares(run_id="comparison-run")

    assert compare_metadata(baseline, new) == []


# Moving a field from result to volatile suppresses the baseline's copy.
def test_a_new_declaration_suppresses_a_baseline_result_key() -> None:
    baseline = _envelope(run_id="baseline-run")
    new = _declares(run_id="comparison-run")

    assert compare_metadata(baseline, new) == []


# The rule is symmetric: a baseline declaration also suppresses a new key.
def test_a_baseline_declaration_suppresses_a_new_result_key() -> None:
    baseline = _declares(run_id="baseline-run")
    new = _envelope(run_id="comparison-run")

    assert compare_metadata(baseline, new) == []


# Declarations are read from both entries, whichever side holds the value.
def test_declared_keys_are_unioned_across_both_entries() -> None:
    baseline = {"result": {"alpha": 1, "beta": 1}, "volatile": {"alpha": 0}}
    new = {"result": {"alpha": 2, "beta": 2}, "volatile": {"beta": 0}}

    assert declared_volatile_keys(baseline, new) == {"alpha", "beta"}
    assert compare_metadata(baseline, new) == []


# A result key nobody declares still differs, and says why it is unknown.
def test_an_undeclared_result_key_still_differs() -> None:
    baseline = {"result": {"score": 1}, "volatile": {"run_id": "a"}}
    new = {"result": {"score": 2}, "volatile": {"run_id": "b"}}

    differences = compare_metadata(baseline, new)

    assert [difference.path for difference in differences] == ["result.score"]
    assert differences[0].note == "unclassified field"


# A volatile block on one side only is not a top-level key difference.
def test_a_one_sided_volatile_block_is_not_a_difference() -> None:
    baseline = _envelope(status="ok")
    new = _declares(run_id="comparison-run")
    new["result"] = {"status": "ok"}

    assert compare_metadata(baseline, new) == []


# Names nested inside a volatile block are declared too.
def test_nested_volatile_names_are_declared() -> None:
    metadata = {"volatile": {"timings": {"algorithm": 1.0}}}

    assert declared_volatile_keys(metadata, metadata) == {
        "timings",
        "algorithm",
    }


# A volatile value that is not a mapping declares nothing.
def test_a_non_mapping_volatile_block_declares_nothing() -> None:
    assert declared_volatile_keys({"volatile": ["run_id"]}, {}) == frozenset()


# The declared names do not depend on which side is given first.
def test_declared_keys_do_not_depend_on_argument_order() -> None:
    baseline = {"volatile": {"run_id": "a"}}
    new = {"volatile": {"timestamp": "b"}}

    assert declared_volatile_keys(baseline, new) == declared_volatile_keys(
        new, baseline
    )


# The census does not report a field its own entry declares volatile.
def test_census_excludes_declared_volatile_keys() -> None:
    metadata = _envelope(mystery=1)
    metadata["volatile"] = {"mystery": "declared"}

    assert unknown_result_keys(metadata) == set()


# Comparing leaves both envelopes exactly as they were.
def test_comparison_leaves_the_envelopes_unchanged() -> None:
    baseline = _declares(run_id="baseline-run")
    new = _declares(run_id="comparison-run")

    compare_metadata(baseline, new)

    assert baseline["volatile"] == {"run_id": "baseline-run"}
    assert new["volatile"] == {"run_id": "comparison-run"}


# A parameter recorded as null matches one an older entry omits.
def test_a_null_parameter_matches_an_absent_one() -> None:
    baseline = {"parameters": {}}
    new = {"parameters": {"context": None}}

    assert compare_metadata(baseline, new) == []


# Null-valued parameters are dropped at any depth of the block.
def test_a_nested_null_parameter_matches_an_absent_one() -> None:
    baseline = {"parameters": {"aggregate": {}}}
    new = {"parameters": {"aggregate": {"stage": None}}}

    assert compare_metadata(baseline, new) == []


# Parameters held inside a list are normalised too.
def test_null_parameters_inside_a_list_are_dropped() -> None:
    baseline = {"parameters": {"items": [{"stage": "a"}]}}
    new = {"parameters": {"items": [{"stage": "a", "note": None}]}}

    assert compare_metadata(baseline, new) == []


# A parameter that gains a value is still a difference.
def test_a_parameter_that_gains_a_value_differs() -> None:
    baseline = {"parameters": {}}
    new = {"parameters": {"context": "networks/asia/asia_context.json"}}

    differences = compare_metadata(baseline, new)

    assert [difference.path for difference in differences] == [
        "parameters.context"
    ]


# A parameter that loses its value is still a difference.
def test_a_parameter_that_loses_its_value_differs() -> None:
    baseline = {"parameters": {"threshold": 0.3}}
    new = {"parameters": {"threshold": None}}

    differences = compare_metadata(baseline, new)

    assert [difference.path for difference in differences] == [
        "parameters.threshold"
    ]


# A null result field is a value, so it is not dropped with the parameters.
def test_a_null_result_field_still_differs() -> None:
    baseline = {"result": {}}
    new = {"result": {"error": None}}

    assert compare_metadata(baseline, new)


# Dropping null parameters leaves the caller's envelope untouched.
def test_null_parameters_are_not_removed_from_the_input() -> None:
    new = {"parameters": {"context": None}}

    compare_metadata({"parameters": {}}, new)

    assert new["parameters"] == {"context": None}


# A parameters block that is not a mapping is compared as it stands.
def test_a_non_mapping_parameters_block_is_compared() -> None:
    baseline = {"parameters": []}
    new = {"parameters": ["context"]}

    assert compare_metadata(baseline, new)
