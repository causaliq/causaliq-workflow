"""Path translation for an isolated compare run.

A compare run writes into a temporary root and reads the baseline where
it lives. Translation is a prefix rewrite rather than a registry of
declared outputs: every path under the run's anchor maps to the same
relative path under the root, so a chained step, a matrix derived from an
input cache and a sibling file written beside an output all behave as they
do in a normal run, whatever order they are first seen in.

A path outside the anchor is external - a dataset, a reference network or
a legacy trace store - and maps into an external subdirectory so that a
write is still contained.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

__all__ = ["BASELINE_DIR", "PathMap", "canonical", "contained_name"]

_EXTERNAL = "_external"
_EXTERNAL_KEY_LENGTH = 12

BASELINE_DIR = "_baseline"
"""Directory under the temporary root that holds the baseline copies."""


def canonical(path: str | Path) -> str:
    """Return the absolute, case-normalised text of a path.

    Args:
        path: Path to canonicalise.

    Returns:
        Absolute text with the platform's case convention applied, so
        ``../results/x.db`` and ``results/x.db`` compare equal.
    """
    return os.path.normcase(os.path.abspath(str(path)))


def contained_name(path: str | Path, root: str | Path) -> str:
    """Return a name for a copy that cannot leave the given root.

    A path under the root keeps its own relative path, so a copy of it
    stands for the artefact the workflow names. A path outside the root is
    named by a digest instead: a relative path between two unrelated trees
    climbs out of the root with ``..``, which writes outside the isolated
    area, and on macOS reaches a directory the run may not even read.

    Args:
        path: Path being copied.
        root: Directory the copy must stay under.

    Returns:
        A relative name that is always below ``root``.
    """
    text = canonical(path)
    base = canonical(root)
    if _under(text, base):
        return _relative(text, base)
    return _external_name(text)


class PathMap:
    """Prefix rewrite between a workflow's anchor and a temporary root.

    Attributes:
        anchor: Canonical root of the original run.
        root: Canonical root of the isolated run.
    """

    def __init__(self, anchor: str | Path, root: str | Path) -> None:
        """Record the two roots the map rewrites between.

        Args:
            anchor: Directory the workflow's relative paths resolve
                against, normally the working directory.
            root: Temporary directory of the isolated run.
        """
        self.anchor = canonical(anchor)
        self.root = canonical(root)
        self._externals: dict[str, str] = {}

    def is_internal(self, path: str | Path) -> bool:
        """Return True when a path lies under the anchor.

        Args:
            path: Path to test.

        Returns:
            True when the path is an output of the workflow rather than
            an input it reads.
        """
        return _under(self._resolved(path), self.anchor)

    def is_temp(self, path: str | Path) -> bool:
        """Return True when a path lies under the temporary root.

        Args:
            path: Path to test.

        Returns:
            True when the path belongs to the isolated run.
        """
        return _under(self._resolved(path), self.root)

    def to_temp(self, path: str | Path) -> Path:
        """Return the path the isolated run should read or write.

        Args:
            path: Path as the workflow wrote it.

        Returns:
            The mirrored path under the temporary root, or a hashed
            path under the root's external directory when the path lies
            outside the anchor. The spelling the workflow used is
            remembered, so a value the run records as a temporary path
            normalises back to it.
        """
        text = self._resolved(path)
        if _under(text, self.anchor):
            return Path(self.root, _relative(text, self.anchor))
        name = _external_name(text)
        self._externals[name] = str(path)
        return Path(self.root, name)

    def normalise(self, text: str) -> str:
        """Return a recorded text with the temporary root removed.

        Both sides of a comparison are passed through this, so a value
        the compare run recorded as a temporary path compares equal to
        the baseline's own path.

        Args:
            text: Value to normalise.

        Returns:
            The path relative to whichever root contains it, so the two
            roots agree; an external path returns the spelling the
            workflow used for it, and any other text is returned
            unchanged.
        """
        if not text:
            return text
        text_path = self._resolved(text)
        if _under(text_path, self.root):
            relative = _without_baseline(_relative(text_path, self.root))
            return self._externals.get(relative, relative)
        if _under(text_path, self.anchor):
            return _relative(text_path, self.anchor)
        return text

    def resolve(self, path: str | Path) -> Path:
        """Return a workflow path made absolute against the anchor.

        Args:
            path: Path as the workflow wrote it.

        Returns:
            The path the workflow names, resolved against the anchor
            rather than against whatever directory the run holds.
        """
        return Path(self._resolved(path))

    def _resolved(self, path: str | Path) -> str:
        """Return a path made absolute, resolving against the anchor.

        A workflow writes paths relative to the directory it runs from,
        so a relative path is read against the anchor rather than
        against whatever directory the compare run currently holds.
        """
        text = str(path)
        if not os.path.isabs(text):
            return canonical(Path(self.anchor, text))
        return canonical(text)


def _under(text: str, root: str) -> bool:
    """Return True when a canonical path lies under a canonical root."""
    return text == root or text.startswith(root + os.sep)


def _relative(text: str, root: str) -> str:
    """Return the part of a canonical path below a canonical root."""
    return os.path.relpath(text, root)


def _without_baseline(relative: str) -> str:
    """Return a temporary relative path without its baseline directory.

    A copy of a baseline artefact lives under the root's baseline
    directory, but it stands for the workflow's own path, so that is what
    a recorded value must normalise to.
    """
    prefix = BASELINE_DIR + os.sep
    if relative.startswith(prefix):
        return relative[len(prefix) :]
    return relative


def _external_name(text: str) -> str:
    """Return the root-relative name that contains an external path."""
    return os.path.join(_EXTERNAL, _external_key(text), Path(text).name)


def _external_key(text: str) -> str:
    """Return a short, stable key for a path outside the anchor."""
    digest = hashlib.sha1(text.encode("utf-8")).hexdigest()
    return digest[:_EXTERNAL_KEY_LENGTH]
