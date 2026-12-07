"""Unit tests for the isolated area of a compare run."""

from pathlib import Path
from typing import Any

import pytest

from causaliq_workflow.cache import CacheEntry, WorkflowCache
from causaliq_workflow.compare.report import Verdict
from causaliq_workflow.compare.session import (
    NO_BASELINE,
    NO_BASELINE_ENTRY,
    NO_ENTRY,
    CompareError,
    CompareSession,
)
from causaliq_workflow.compare.values import ValuePolicy


def _session(tmp_path: Path, **kwargs: Any) -> CompareSession:
    """Return a session anchored on a fresh directory."""
    anchor = tmp_path / "anchor"
    anchor.mkdir(exist_ok=True)
    return CompareSession(anchor, compare_dir=tmp_path, **kwargs)


def _write(path: Path, text: str) -> Path:
    """Write text to a path, creating its parent directory."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    return path


def _cache(path: Path, shd: int, network: str = "asia") -> None:
    """Write a one-entry cache holding a metrics object."""
    path.parent.mkdir(parents=True, exist_ok=True)
    entry = CacheEntry(metadata={"result": {"shd": shd}})
    entry.add_object("metrics", "json", f'{{"shd": {shd}}}', "evaluate")
    with WorkflowCache(path) as cache:
        cache.put_typed({"network": network}, entry)


# The temporary root is removed when the session closes.
def test_close_removes_the_temporary_root(tmp_path: Path) -> None:
    session = _session(tmp_path)
    root = session.root

    session.close()

    assert not root.exists()


# A kept session leaves its temporary area in place.
def test_keep_retains_the_temporary_root(tmp_path: Path) -> None:
    session = _session(tmp_path, keep=True)

    with session:
        root = session.root

    assert root.exists()


# A declared output is mirrored, and its directory created.
def test_write_path_mirrors_an_output(tmp_path: Path) -> None:
    session = _session(tmp_path)

    written = Path(session.write_path("results/x.csv"))

    assert written.parent.is_dir()
    assert written.parent.parent == session.root


# A path this run produced is read from the isolated area.
def test_read_path_prefers_this_run(tmp_path: Path) -> None:
    session = _session(tmp_path)
    fresh = _write(Path(session.write_path("results/x.csv")), "new")

    assert Path(session.read_path("results/x.csv")) == fresh


# A path only the baseline holds is read from a copy of it.
def test_read_path_copies_the_baseline(tmp_path: Path) -> None:
    session = _session(tmp_path)
    baseline = _write(session.anchor / "results" / "x.csv", "old")

    read = Path(session.read_path("results/x.csv"))

    assert read != baseline
    assert read.read_bytes() == b"old"
    assert baseline.read_bytes() == b"old"


# A path neither side holds points inside the run, never at the anchor.
def test_read_path_points_inside_the_run(tmp_path: Path) -> None:
    session = _session(tmp_path)

    read = Path(session.read_path("results/absent.csv"))

    assert read == session.paths.to_temp("results/absent.csv")


# An external input is read where it lives.
def test_read_path_leaves_an_external_input(tmp_path: Path) -> None:
    session = _session(tmp_path)
    external = str(tmp_path / "external" / "data.csv")

    assert session.read_path(external) == external


# Every path-valued parameter is translated, and nothing else is touched.
def test_read_paths_translates_path_parameters(tmp_path: Path) -> None:
    session = _session(tmp_path)
    inputs = {
        "input": ["results/a.db", "results/b.db"],
        "reference": "refs/asia.xdsl",
        "trace": "results/trace.db",
        "metric": "shd",
        "sample_size": None,
    }

    resolved = session.read_paths(inputs)

    assert all(
        Path(item).is_relative_to(session.root) for item in resolved["input"]
    )
    assert resolved["metric"] == "shd"
    assert resolved["sample_size"] is None
    assert inputs["input"] == ["results/a.db", "results/b.db"]


# A path parameter that holds no value is left alone.
def test_read_paths_accepts_an_empty_parameter(tmp_path: Path) -> None:
    session = _session(tmp_path)

    assert session.read_paths({"input": None})["input"] is None


# A baseline artefact is copied once and its digest recorded.
def test_copy_baseline_copies_once(tmp_path: Path) -> None:
    session = _session(tmp_path)
    baseline = _write(tmp_path / "base" / "x.db", "payload")

    first = session.copy_baseline(baseline)
    again = session.copy_baseline(baseline)

    assert first == again
    assert first.read_bytes() == b"payload"
    assert list(session.baseline_digests().values())


# SQLite side files travel with the database they belong to.
def test_copy_baseline_carries_the_side_files(tmp_path: Path) -> None:
    session = _session(tmp_path)
    baseline = _write(tmp_path / "base" / "x.db", "payload")
    _write(Path(str(baseline) + "-wal"), "wal")

    copied = session.copy_baseline(baseline)

    assert Path(str(copied) + "-wal").read_bytes() == b"wal"


# A baseline outside the anchor is copied inside the run's own area.
def test_copy_baseline_contains_an_external_baseline(
    tmp_path: Path,
) -> None:
    session = _session(tmp_path)
    outside = _write(tmp_path / "outside" / "x.db", "payload")

    copied = session.copy_baseline(outside)

    assert copied.is_relative_to(session.root)
    assert copied.read_bytes() == b"payload"


# An output outside the anchor is compared, and names one path both runs.
def test_an_external_output_compares_identical(tmp_path: Path) -> None:
    session = _session(tmp_path)
    outside = _write(tmp_path / "outside" / "x.md", "one\n")
    _write(Path(session.write_path(str(outside))), "one\n")

    comparison = session.compare_output(str(outside))

    assert comparison.verdict is Verdict.IDENTICAL
    assert session.policy.normalise_path is not None
    assert session.policy.normalise_path(
        session.write_path(str(outside))
    ) == str(outside)


# A baseline that changed during the run is reported, not ignored.
def test_verify_baseline_detects_a_change(tmp_path: Path) -> None:
    session = _session(tmp_path)
    baseline = _write(tmp_path / "base" / "x.db", "payload")
    session.copy_baseline(baseline)

    _write(baseline, "changed")

    with pytest.raises(CompareError):
        session.verify_baseline()


# A baseline root re-roots internal paths and leaves externals in place.
def test_baseline_root_reroots_internal_paths(tmp_path: Path) -> None:
    base = tmp_path / "baseline"
    session = _session(tmp_path, baseline_root=base)
    external = str(tmp_path / "ext" / "y.db")

    assert session.baseline_path("results/x.db") == base / "results" / "x.db"
    assert session.baseline_path(external) == Path(external)

    _write(base / "results" / "x.db", "payload")
    copied = session.copy_baseline(base / "results" / "x.db")

    assert copied.parent == session.root / "_baseline" / "results"


# Two identical file outputs compare as identical.
def test_identical_file_outputs(tmp_path: Path) -> None:
    session = _session(tmp_path)
    _write(session.anchor / "results" / "t.md", "one\n")
    _write(Path(session.write_path("results/t.md")), "one\n")

    comparison = session.compare_output("results/t.md")

    assert comparison.verdict is Verdict.IDENTICAL
    assert session.failed is False


# A changed file output fails the run.
def test_changed_file_output(tmp_path: Path) -> None:
    session = _session(tmp_path)
    _write(session.anchor / "results" / "t.md", "one\n")
    _write(Path(session.write_path("results/t.md")), "two\n")

    comparison = session.compare_output("results/t.md")

    assert comparison.verdict is Verdict.DIFFERENT
    assert session.failed is True


# An output with no baseline is reported, not failed.
def test_missing_baseline_is_reported(tmp_path: Path) -> None:
    session = _session(tmp_path)

    comparison = session.compare_output("results/absent.md")

    assert comparison.verdict is Verdict.NO_BASELINE
    assert comparison.detail == NO_BASELINE
    assert session.failed is False
    assert session.declared == ["results/absent.md"]


# Two identical cache entries compare as identical.
def test_identical_cache_entries(tmp_path: Path) -> None:
    session = _session(tmp_path)
    _cache(session.anchor / "results" / "m.db", 12)
    _cache(Path(session.write_path("results/m.db")), 12)

    comparison = session.compare_output("results/m.db", {"network": "asia"})

    assert comparison.verdict is Verdict.IDENTICAL


# A changed metric in a cache entry is reported at its field.
def test_changed_cache_entry(tmp_path: Path) -> None:
    session = _session(tmp_path)
    _cache(session.anchor / "results" / "m.db", 12)
    _cache(Path(session.write_path("results/m.db")), 13)

    comparison = session.compare_output("results/m.db", {"network": "asia"})

    assert comparison.verdict is Verdict.DIFFERENT
    assert comparison.differences[0].path == "result.shd"


# A key the baseline cache does not hold has no baseline to compare.
def test_cache_key_missing_from_the_baseline(tmp_path: Path) -> None:
    session = _session(tmp_path)
    _cache(session.anchor / "results" / "m.db", 12, "asia")
    _cache(Path(session.write_path("results/m.db")), 12, "sachs")

    comparison = session.compare_output("results/m.db", {"network": "sachs"})

    assert comparison.verdict is Verdict.NO_BASELINE
    assert comparison.detail == NO_BASELINE_ENTRY


# A key this run did not write cannot be compared.
def test_cache_entry_not_produced(tmp_path: Path) -> None:
    session = _session(tmp_path)
    _cache(session.anchor / "results" / "m.db", 12, "sachs")
    _cache(Path(session.write_path("results/m.db")), 12, "asia")

    comparison = session.compare_output("results/m.db", {"network": "sachs"})

    assert comparison.verdict is Verdict.NOT_COMPARABLE
    assert comparison.detail == NO_ENTRY


# A cache this run never wrote has no entry to compare.
def test_cache_file_not_written(tmp_path: Path) -> None:
    session = _session(tmp_path)
    _cache(session.anchor / "results" / "m.db", 12)

    comparison = session.compare_output("results/m.db", {"network": "asia"})

    assert comparison.verdict is Verdict.NOT_COMPARABLE
    assert comparison.detail == NO_ENTRY


# The run's own policy carries the path normaliser.
def test_policy_carries_the_normaliser(tmp_path: Path) -> None:
    session = _session(tmp_path)

    assert session.policy.normalise_path is not None


# A caller's own normaliser is not replaced.
def test_caller_normaliser_is_kept(tmp_path: Path) -> None:
    def constant(text: str) -> str:
        return "same"

    session = _session(tmp_path, policy=ValuePolicy(normalise_path=constant))

    assert session.policy.normalise_path is constant


# The summary counts the verdicts of the outputs compared.
def test_summary_counts_the_verdicts(tmp_path: Path) -> None:
    session = _session(tmp_path)

    session.compare_output("results/absent.md")

    assert session.summary() == "COMPARED 1 output: 1 no baseline"


# The payload records the summary, the verdict and the outputs.
def test_payload_records_the_comparisons(tmp_path: Path) -> None:
    session = _session(tmp_path)

    session.compare_output("results/absent.md")

    payload = session.payload()

    assert payload["failed"] is False
    assert payload["summary"].startswith("COMPARED 1 output")
    assert payload["compared_nothing"] is True
    assert payload["outputs"][0]["verdict"] == "NO_BASELINE"


# A run whose outputs all lacked a baseline compared nothing.
def test_compared_nothing_when_every_output_lacks_a_baseline(
    tmp_path: Path,
) -> None:
    session = _session(tmp_path)

    session.compare_output("results/absent.md")

    assert session.compared_nothing is True


# One output with a baseline means the run did compare something.
def test_compared_nothing_is_false_after_a_comparison(
    tmp_path: Path,
) -> None:
    session = _session(tmp_path)
    _write(session.anchor / "results" / "t.md", "one\n")
    _write(Path(session.write_path("results/t.md")), "one\n")

    session.compare_output("results/t.md")

    assert session.compared_nothing is False


# A run that compared no output at all is not refused for that reason.
def test_compared_nothing_needs_a_comparison(tmp_path: Path) -> None:
    assert _session(tmp_path).compared_nothing is False


# A step that produced nothing, with no baseline entry either, is skipped.
def test_a_skipped_step_without_a_baseline_entry_is_skipped(
    tmp_path: Path,
) -> None:
    session = _session(tmp_path)
    _cache(session.anchor / "results" / "x.db", shd=1, network="asia")

    comparison = session.compare_output(
        "results/x.db", {"network": "cancer"}, skipped=True
    )

    assert comparison.verdict is Verdict.SKIPPED
    assert session.failed is False


# A skipped step whose baseline holds the entry has lost an output.
def test_a_skipped_step_reports_a_lost_entry(tmp_path: Path) -> None:
    session = _session(tmp_path)
    _cache(session.anchor / "results" / "x.db", shd=1, network="asia")

    comparison = session.compare_output(
        "results/x.db", {"network": "asia"}, skipped=True
    )

    assert comparison.verdict is Verdict.DIFFERENT
    assert comparison.differences[0].note == "step skipped"
    assert session.failed is True


# A skipped step that wrote its output anyway is compared normally.
def test_a_skipped_step_that_wrote_its_output_is_compared(
    tmp_path: Path,
) -> None:
    session = _session(tmp_path)
    _write(session.anchor / "results" / "t.md", "one\n")
    _write(Path(session.write_path("results/t.md")), "one\n")

    comparison = session.compare_output("results/t.md", skipped=True)

    assert comparison.verdict is Verdict.IDENTICAL


# A skipped step whose baseline file exists has lost that output.
def test_a_skipped_step_reports_a_lost_file(tmp_path: Path) -> None:
    session = _session(tmp_path)
    _write(session.anchor / "results" / "t.md", "one\n")

    comparison = session.compare_output("results/t.md", skipped=True)

    assert comparison.verdict is Verdict.DIFFERENT
    assert comparison.differences[0].path == "results/t.md"
