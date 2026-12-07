"""The isolated area of one compare run.

A compare run re-executes a workflow into a temporary root and compares
each declared output with the baseline an earlier run left behind. This
module owns that area: the temporary root, the baseline copies, the
translation of the paths a step reads, and the guard that proves the
baseline was not modified.

The baseline is never opened where it lives. Opening a workflow cache
creates its schema and switches the file into write-ahead logging, so a
read is a write; every baseline artefact a comparison needs is copied
first, and the copy is what the read and the comparison both use.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Callable

from causaliq_workflow.compare.files import compare_path
from causaliq_workflow.compare.objects import compare_cache_entry
from causaliq_workflow.compare.paths import (
    BASELINE_DIR,
    PathMap,
    canonical,
    contained_name,
)
from causaliq_workflow.compare.report import (
    MISSING,
    ComparisonResult,
    Difference,
    OutputComparison,
    Verdict,
    format_summary_line,
)
from causaliq_workflow.compare.values import ValuePolicy

__all__ = [
    "CompareError",
    "CompareOptions",
    "CompareSession",
    "NO_BASELINE",
    "NO_BASELINE_ENTRY",
    "NO_ENTRY",
    "SKIPPED_REASON",
]

NO_BASELINE = "no baseline"
"""Reason recorded when the baseline artefact is absent."""

NO_BASELINE_ENTRY = "no baseline entry"
"""Reason recorded when the baseline cache holds no entry for the key."""

NO_ENTRY = "no entry was produced"
"""Reason recorded when this run wrote no entry for the key."""

SKIPPED_REASON = "the step was skipped"
"""Reason recorded when a step produced nothing and the baseline holds
nothing for its key either."""

_REASON_VERDICTS = {
    NO_BASELINE: Verdict.NO_BASELINE,
    NO_BASELINE_ENTRY: Verdict.NO_BASELINE,
    SKIPPED_REASON: Verdict.SKIPPED,
}
"""The verdict each reason for a non-comparable result implies."""

_READ_PARAMETERS = ("input", "reference", "trace")
"""Step parameters naming a path the action reads."""

_SIDE_SUFFIXES = ("-wal", "-shm")
"""Side files SQLite keeps beside a database in write-ahead logging."""

_CACHE_SUFFIX = ".db"
"""Output suffix that names a workflow cache."""

Translate = Callable[[str], str]


class CompareError(Exception):
    """Raised when a compare run cannot continue safely."""

    pass


@dataclass(frozen=True)
class CompareOptions:
    """How a compare run isolates itself and what it compares against.

    Attributes:
        baseline_root: Directory the baseline lives under, when it is not
            the workflow's own layout.
        compare_dir: Directory for the temporary root, when it should not
            be the system temporary directory.
        policy: Comparison rules.
        keep: Retain the temporary area after the run.
    """

    baseline_root: str | None = None
    compare_dir: str | None = None
    policy: ValuePolicy = ValuePolicy()
    keep: bool = False


class CompareSession:
    """The isolated area of one compare run.

    Attributes:
        root: Temporary directory the run writes into.
        baseline_root: Directory the baseline is read from.
        policy: Comparison rules, carrying this run's path normaliser.
        declared: Outputs the workflow declared, in the order met.
        comparisons: Comparisons made so far, in the same order.
    """

    def __init__(
        self,
        anchor: str | Path | None = None,
        *,
        baseline_root: str | Path | None = None,
        compare_dir: str | Path | None = None,
        policy: ValuePolicy | None = None,
        keep: bool = False,
    ) -> None:
        """Create the temporary area and the map that isolates it.

        Args:
            anchor: Directory the workflow's relative paths resolve
                against; the working directory by default.
            baseline_root: Directory the baseline artefacts live under,
                when it is not the workflow's own layout.
            compare_dir: Directory for the temporary root, when it should
                not be the system temporary directory.
            policy: Comparison rules; the portable defaults when omitted.
            keep: Retain the temporary area after the run.
        """
        self.anchor = Path(anchor) if anchor else Path.cwd()
        self.root = Path(
            tempfile.mkdtemp(prefix="cqflow-compare-", dir=compare_dir)
        )
        self.paths = PathMap(self.anchor, self.root)
        self.baseline_root = Path(baseline_root) if baseline_root else None
        self.policy = _with_normaliser(policy, self.paths.normalise)
        self.keep = keep
        self.declared: list[str] = []
        self.comparisons: list[OutputComparison] = []
        self._copies: dict[str, Path] = {}
        self._digests: dict[str, str] = {}

    @classmethod
    def open(
        cls,
        options: CompareOptions,
        anchor: str | Path | None = None,
    ) -> "CompareSession":
        """Return a session configured by a run's options.

        Args:
            options: How the run isolates and compares.
            anchor: Directory the workflow runs from; the working
                directory by default.

        Returns:
            A new session whose temporary root already exists.
        """
        return cls(
            anchor,
            baseline_root=options.baseline_root,
            compare_dir=options.compare_dir,
            policy=options.policy,
            keep=options.keep,
        )

    def payload(self) -> dict[str, Any]:
        """Return the run's comparisons as a JSON-serialisable record.

        Returns:
            Mapping with the summary line, whether the run failed, whether
            it compared nothing at all, and one record per declared output.
        """
        return {
            "summary": self.summary(),
            "failed": self.failed,
            "compared_nothing": self.compared_nothing,
            "outputs": [item.to_payload() for item in self.comparisons],
        }

    def __enter__(self) -> "CompareSession":
        """Enter the session.

        Returns:
            The session itself, for use as a context manager.
        """
        return self

    def __exit__(self, *exc_info: object) -> None:
        """Leave the session, removing the temporary area unless kept."""
        self.close()

    def close(self) -> None:
        """Remove the temporary area unless the run asked to keep it."""
        if not self.keep:
            shutil.rmtree(self.root, ignore_errors=True)

    @property
    def failed(self) -> bool:
        """Return True when at least one output differed."""
        return any(item.verdict.is_failure for item in self.comparisons)

    @property
    def compared_nothing(self) -> bool:
        """Return True when no output had a baseline to compare against.

        A run whose every comparison was ``NO_BASELINE`` checked nothing:
        no output had a previous file to compare with. Passing such a run
        would let a forgotten ``--mode=run`` look like reproducibility, so
        the caller refuses it instead.
        """
        return bool(self.comparisons) and all(
            item.verdict is Verdict.NO_BASELINE for item in self.comparisons
        )

    def summary(self) -> str:
        """Return the run-level compare summary.

        Returns:
            Text such as ``COMPARED 6 outputs: 5 identical, 1 not
            comparable``.
        """
        return format_summary_line(self.comparisons)

    def read_paths(self, inputs: dict[str, Any]) -> dict[str, Any]:
        """Return a step's inputs with the paths it reads translated.

        Args:
            inputs: Resolved step inputs.

        Returns:
            A copy whose ``input``, ``reference`` and ``trace`` values
            name the isolated area, the baseline copy or the original
            external file.
        """
        resolved = dict(inputs)
        for name in _READ_PARAMETERS:
            if name in resolved:
                resolved[name] = _translated(resolved[name], self.read_path)
        return resolved

    def read_path(self, value: str) -> str:
        """Return the path the run should read for a workflow path.

        Args:
            value: Path as the workflow wrote it.

        Returns:
            The isolated copy when this run produced the file, the
            baseline copy when only the baseline holds it, the isolated
            path when neither holds it, and the path itself when it
            names an external input.
        """
        target = self.paths.to_temp(value)
        if target.exists():
            return str(target)
        baseline = self.baseline_path(value)
        if baseline.exists():
            return str(self.copy_baseline(baseline))
        if self.paths.is_internal(value):
            return str(target)
        return value

    def write_path(self, value: str) -> str:
        """Return the path the run should write for a declared output.

        Args:
            value: Path as the workflow wrote it.

        Returns:
            The mirrored path under the temporary root, whose directory
            has been created.
        """
        target = self.paths.to_temp(value)
        target.parent.mkdir(parents=True, exist_ok=True)
        return str(target)

    def baseline_path(self, value: str) -> Path:
        """Return where the baseline artefact for a workflow path lives.

        Args:
            value: Path as the workflow wrote it.

        Returns:
            The same path under the baseline root when one is set, and
            the path itself otherwise. An external input has no baseline
            mirror, so it is read where it lives.
        """
        resolved = self.paths.resolve(value)
        if self.baseline_root is None or not self.paths.is_internal(value):
            return resolved
        return self.baseline_root / _relative_name(str(resolved), self.anchor)

    def copy_baseline(self, baseline: Path) -> Path:
        """Copy a baseline artefact once and return the copy's path.

        The copy is what later reads and comparisons use, so the
        baseline file itself is never opened.

        Args:
            baseline: Baseline artefact to copy.

        Returns:
            The copy under the session's baseline directory.
        """
        key = str(baseline)
        if key in self._copies:
            return self._copies[key]
        target = self._copy_target(baseline)
        target.parent.mkdir(parents=True, exist_ok=True)
        self._digests[key] = _digest(baseline)
        for source in _sqlite_family(baseline):
            copy_to = Path(str(target) + _side_suffix(source, baseline))
            shutil.copy2(source, copy_to)
        self._copies[key] = target
        return target

    def baseline_digests(self) -> dict[str, str]:
        """Return the recorded digest of every baseline artefact read.

        Returns:
            Mapping of baseline path to the SHA-256 digest taken when it
            was first copied.
        """
        return dict(self._digests)

    def verify_baseline(self) -> None:
        """Raise when a baseline artefact changed during the run.

        Raises:
            CompareError: If a baseline file's digest no longer matches
                the one recorded when it was copied.
        """
        for path, expected in self._digests.items():
            if _digest(Path(path)) != expected:
                raise CompareError(f"baseline file changed: {path}")

    def compare_output(
        self,
        output: str,
        matrix_values: dict[str, Any] | None = None,
        skipped: bool = False,
    ) -> OutputComparison:
        """Compare one declared output with its baseline.

        Args:
            output: The step's declared ``output``, as written.
            matrix_values: Key of the entry to compare in a cache.
            skipped: Whether the step produced nothing, so the output was
                never written. A baseline that holds the output anyway is
                reported as a difference.

        Returns:
            The recorded comparison.
        """
        self.declared.append(output)
        baseline = self.baseline_path(output)
        if not baseline.exists():
            missing = OutputComparison(
                output, _kind(output), Verdict.NO_BASELINE, detail=NO_BASELINE
            )
            return self._record(missing)
        if _is_cache(output):
            result = self._compare_cache(
                output, baseline, matrix_values or {}, skipped
            )
        elif skipped:
            result = _skipped_path(
                output, baseline, self.paths.to_temp(output), self.policy
            )
        else:
            result = compare_path(
                baseline, self.paths.to_temp(output), self.policy
            )
        return self._record(_as_comparison(output, result))

    def _compare_cache(
        self,
        output: str,
        baseline: Path,
        matrix_values: dict[str, Any],
        skipped: bool,
    ) -> ComparisonResult:
        """Compare the entry this run wrote with the baseline's entry."""
        expected = self._cached_entry(baseline, matrix_values)
        if skipped:
            return _skipped_entry(expected)
        if expected is None:
            return ComparisonResult([], reason=NO_BASELINE_ENTRY)
        actual = self._cached_entry(self.paths.to_temp(output), matrix_values)
        if actual is None:
            return ComparisonResult([], reason=NO_ENTRY)
        return compare_cache_entry(expected, actual, self.policy)

    def _cached_entry(
        self,
        path: Path,
        matrix_values: dict[str, Any],
    ) -> Any:
        """Return one entry from a cache, copying a baseline first."""
        from causaliq_workflow.cache import WorkflowCache

        source = path if self.paths.is_temp(path) else self.copy_baseline(path)
        if not source.exists():
            return None
        with WorkflowCache(source) as cache:
            return cache.get(matrix_values)

    def _record(self, comparison: OutputComparison) -> OutputComparison:
        """Record a comparison and return it."""
        self.comparisons.append(comparison)
        return comparison

    def _copy_target(self, baseline: Path) -> Path:
        """Return where a baseline artefact's copy belongs.

        The copy always lands under the temporary root. A baseline outside
        the root - an absolute output, or a `--baseline-root` on another
        tree - is named by a digest rather than by a relative path, which
        would climb out of the root and write outside the isolated area.
        """
        root = self.baseline_root or self.anchor
        return self.root / BASELINE_DIR / contained_name(baseline, root)


def _with_normaliser(
    policy: ValuePolicy | None,
    normalise: Translate,
) -> ValuePolicy:
    """Return the policy carrying this run's path normaliser."""
    if policy is not None and policy.normalise_path is not None:
        return policy
    return replace(policy or ValuePolicy(), normalise_path=normalise)


def _translated(value: Any, translate: Translate) -> Any:
    """Return a path-valued parameter with every path translated."""
    if isinstance(value, str):
        return translate(value)
    if isinstance(value, (list, tuple)):
        return [_translated(item, translate) for item in value]
    return value


def _skipped_entry(expected: Any) -> ComparisonResult:
    """Return the comparison for a skipped step's cache entry.

    A step that produced nothing agrees with a baseline that holds nothing
    for its key. A baseline that holds an entry means this run stopped
    producing an output it used to produce, which is a difference.
    """
    if expected is None:
        return ComparisonResult([], reason=SKIPPED_REASON)
    difference = Difference("<entry>", "present", MISSING, "step skipped")
    return ComparisonResult([difference])


def _skipped_path(
    output: str,
    baseline: Path,
    new: Path,
    policy: ValuePolicy,
) -> ComparisonResult:
    """Return the comparison for a skipped step's file output."""
    if new.exists():
        return compare_path(baseline, new, policy)
    difference = Difference(output, "present", MISSING, "step skipped")
    return ComparisonResult([difference])


def _as_comparison(output: str, result: ComparisonResult) -> OutputComparison:
    """Return the comparison that a result represents for an output."""
    kind = _kind(output)
    if not result.is_comparable:
        verdict = _REASON_VERDICTS.get(result.reason, Verdict.NOT_COMPARABLE)
        return OutputComparison(output, kind, verdict, detail=result.reason)
    if result.differences:
        return OutputComparison(
            output, kind, Verdict.DIFFERENT, result.differences
        )
    return OutputComparison(output, kind, Verdict.IDENTICAL)


def _kind(output: str) -> str:
    """Return what an output names."""
    return "cache" if _is_cache(output) else "output"


def _is_cache(output: str) -> bool:
    """Return True when an output names a workflow cache."""
    return str(output).lower().endswith(_CACHE_SUFFIX)


def _sqlite_family(path: Path) -> list[Path]:
    """Return a database and the side files it has."""
    siblings = [
        Path(str(path) + suffix)
        for suffix in _SIDE_SUFFIXES
        if Path(str(path) + suffix).exists()
    ]
    return [path, *siblings]


def _side_suffix(source: Path, baseline: Path) -> str:
    """Return the sibling suffix a copy of a side file needs."""
    return str(source)[len(str(baseline)) :]


def _relative_name(value: str, root: Path) -> str:
    """Return a path's name relative to a root."""
    return os.path.relpath(canonical(value), canonical(root))


def _digest(path: Path) -> str:
    """Return the SHA-256 digest of a file's bytes."""
    return hashlib.sha256(path.read_bytes()).hexdigest()
