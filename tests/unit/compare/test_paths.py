"""Unit tests for compare-run path translation."""

import os
from pathlib import Path

import pytest

from causaliq_workflow.compare.paths import (
    BASELINE_DIR,
    PathMap,
    canonical,
    contained_name,
)


def _map(tmp_path: Path) -> PathMap:
    """Return a map between an anchor and a temporary root."""
    anchor = tmp_path / "anchor"
    root = tmp_path / "root"
    anchor.mkdir()
    root.mkdir()
    return PathMap(anchor, root)


# Text is made absolute against the process directory.
def test_canonical_makes_a_path_absolute() -> None:
    assert Path(canonical(".")) == Path.cwd()


# Both spellings of a workflow path name the same file.
@pytest.mark.parametrize("value", ["results/x.db", "./results/x.db"])
def test_internal_paths_are_recognised(tmp_path: Path, value: str) -> None:
    assert _map(tmp_path).is_internal(value) is True


# A path outside the anchor is an input, not an output.
def test_external_path_is_not_internal(tmp_path: Path) -> None:
    paths = _map(tmp_path)

    assert paths.is_internal(tmp_path / "elsewhere" / "x.db") is False


# A sibling directory sharing a prefix is not under the anchor.
def test_prefix_sibling_is_not_internal(tmp_path: Path) -> None:
    anchor = tmp_path / "anchor"
    anchor.mkdir()
    paths = PathMap(anchor, tmp_path / "root")

    assert paths.is_internal(tmp_path / "anchor-other" / "x") is False


# An internal path maps to the same relative path under the root.
def test_to_temp_mirrors_an_internal_path(tmp_path: Path) -> None:
    paths = _map(tmp_path)

    mirrored = paths.to_temp("results/x.db")

    assert mirrored == Path(paths.root) / "results" / "x.db"


# A workflow path resolves against the anchor, not the process directory.
def test_resolve_uses_the_anchor(tmp_path: Path) -> None:
    paths = _map(tmp_path)

    assert paths.resolve("results/x.db") == (
        tmp_path / "anchor" / "results" / "x.db"
    )
    assert paths.resolve(tmp_path / "elsewhere" / "y.db") == (
        tmp_path / "elsewhere" / "y.db"
    )


# An external path is contained under the root's external directory.
def test_to_temp_contains_an_external_path(tmp_path: Path) -> None:
    paths = _map(tmp_path)

    mirrored = paths.to_temp(tmp_path / "elsewhere" / "legacy.db")

    assert mirrored.parent.parent == Path(paths.root) / "_external"
    assert mirrored.name == "legacy.db"


# Translation is deterministic, and two externals do not collide.
def test_external_translation_is_stable(tmp_path: Path) -> None:
    paths = _map(tmp_path)

    first = paths.to_temp(tmp_path / "a" / "x.db")
    again = paths.to_temp(tmp_path / "a" / "x.db")
    other = paths.to_temp(tmp_path / "b" / "x.db")

    assert first == again
    assert first.parent != other.parent


# The temporary root is recognised as the run's own area.
def test_temporary_paths_are_recognised(tmp_path: Path) -> None:
    paths = _map(tmp_path)

    assert paths.is_temp(paths.to_temp("results/x.db")) is True
    assert paths.is_temp(tmp_path / "anchor" / "results" / "x.db") is False


# A recorded temporary path normalises to the baseline's own path.
def test_normalise_restores_the_baseline_path(tmp_path: Path) -> None:
    paths = _map(tmp_path)

    normalised = paths.normalise(str(paths.to_temp("results/x.db")))

    assert normalised == os.path.join("results", "x.db")


# An absolute baseline path and a temporary path agree once normalised.
def test_normalise_agrees_across_the_two_roots(tmp_path: Path) -> None:
    paths = _map(tmp_path)
    baseline = str(tmp_path / "anchor" / "results" / "x.db")

    assert paths.normalise(baseline) == paths.normalise(
        str(paths.to_temp("results/x.db"))
    )


# Text that is not a path is left alone.
@pytest.mark.parametrize("value", ["", "hc", "asia", "/elsewhere/l.db"])
def test_normalise_leaves_other_text(tmp_path: Path, value: str) -> None:
    assert _map(tmp_path).normalise(value) == value


# A copy of a baseline artefact stands for the workflow's own path.
def test_normalise_strips_the_baseline_directory(tmp_path: Path) -> None:
    paths = _map(tmp_path)
    copy = Path(paths.root) / BASELINE_DIR / "results" / "x.db"

    assert paths.normalise(str(copy)) == os.path.join("results", "x.db")


# A path in the run's own area keeps its relative form.
def test_normalise_keeps_a_produced_path(tmp_path: Path) -> None:
    paths = _map(tmp_path)

    produced = str(paths.to_temp("results/x.db"))

    assert paths.normalise(produced) == os.path.join("results", "x.db")


# A copy of an internal baseline keeps its own relative path.
def test_contained_name_keeps_an_internal_path(tmp_path: Path) -> None:
    paths = _map(tmp_path)
    baseline = tmp_path / "anchor" / "results" / "x.db"

    name = contained_name(baseline, paths.anchor)

    assert name == os.path.join("results", "x.db")


# A copy of an external baseline is named by a digest, never by "..".
def test_contained_name_hashes_an_external_path(tmp_path: Path) -> None:
    paths = _map(tmp_path)

    name = contained_name(tmp_path / "elsewhere" / "legacy.db", paths.anchor)

    assert name.split(os.sep)[0] == "_external"
    assert name.endswith("legacy.db")
    assert ".." not in Path(name).parts


# An external path normalises to the spelling the workflow used.
def test_normalise_restores_an_external_path(tmp_path: Path) -> None:
    paths = _map(tmp_path)
    outside = str(tmp_path / "elsewhere" / "legacy.db")

    mirrored = paths.to_temp(outside)

    assert paths.normalise(str(mirrored)) == outside


# A copy of an external baseline normalises to the same spelling.
def test_normalise_restores_an_external_baseline_copy(
    tmp_path: Path,
) -> None:
    paths = _map(tmp_path)
    outside = str(tmp_path / "elsewhere" / "legacy.db")
    paths.to_temp(outside)
    copy = (
        Path(paths.root) / BASELINE_DIR / contained_name(outside, paths.anchor)
    )

    assert paths.normalise(str(copy)) == outside
