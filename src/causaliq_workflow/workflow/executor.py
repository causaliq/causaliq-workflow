"""Composition of the WorkflowExecutor from its functional mixins."""

from pathlib import Path
from typing import TYPE_CHECKING, Any

from causaliq_workflow.compare.session import CompareError
from causaliq_workflow.registry import ActionRegistry
from causaliq_workflow.workflow.entry_scan import EntryScanMixin
from causaliq_workflow.workflow.execution import ExecutionMixin
from causaliq_workflow.workflow.matrix import MatrixMixin
from causaliq_workflow.workflow.parallel import ActionLimiter
from causaliq_workflow.workflow.patterns import PatternMixin
from causaliq_workflow.workflow.step_runner import StepRunnerMixin
from causaliq_workflow.workflow.step_store import StepStoreMixin
from causaliq_workflow.workflow.subworkflow import SubWorkflowMixin
from causaliq_workflow.workflow.templates import TemplateMixin
from causaliq_workflow.workflow.validation import ValidationMixin
from causaliq_workflow.workflow.validation_entries import (
    EntryValidationMixin,
)

if TYPE_CHECKING:  # pragma: no cover
    from causaliq_workflow.compare.session import (
        CompareOptions,
        CompareSession,
    )


class WorkflowExecutor(
    MatrixMixin,
    TemplateMixin,
    PatternMixin,
    SubWorkflowMixin,
    EntryScanMixin,
    StepRunnerMixin,
    StepStoreMixin,
    ValidationMixin,
    EntryValidationMixin,
    ExecutionMixin,
):
    """Parse and execute GitHub Actions-style workflows.

    This class handles the parsing of YAML workflow files and expansion
    of matrix strategies into individual experiment jobs. It provides
    the foundation for executing multi-step causal discovery workflows
    with parameterised experiments using flexible action parameter
    templating.
    """

    def __init__(self, threads: int = 1) -> None:
        """Initialise workflow executor with action registry.

        Args:
            threads: Number of matrix jobs one workflow step may run in
                parallel. One runs the jobs in sequence.

        Raises:
            ValueError: If threads is not a positive integer.
        """
        valid = isinstance(threads, int) and not isinstance(threads, bool)
        if not valid or threads < 1:
            raise ValueError("threads must be a positive integer")
        self.threads = threads
        self._actions = ActionLimiter(threads)
        self.action_registry = ActionRegistry()
        self._scan_index: dict[str, list[dict[str, Any]]] = {}
        self._environment: dict[str, Any] | None = None
        self._environment_ready = False
        self._source_path: Path | None = None
        self._compare: "CompareSession | None" = None

    @property
    def compare(self) -> "CompareSession | None":
        """Return this run's compare session, if it is comparing."""
        return self._compare

    def open_compare(self, options: "CompareOptions") -> "CompareSession":
        """Open this run's compare session, or return the open one.

        Args:
            options: How the run isolates and compares its outputs.

        Returns:
            The run's session, whose temporary root now exists.
        """
        if self._compare is None:
            from causaliq_workflow.compare.session import CompareSession

            self._compare = CompareSession.open(options)
        return self._compare

    def close_compare(self) -> str | None:
        """Remove the temporary area, reporting a changed baseline.

        Returns:
            A message when a baseline artefact changed during the run,
            otherwise None.
        """
        session = self._compare
        if session is None:
            return None
        self._compare = None
        try:
            session.verify_baseline()
        except CompareError as error:
            return str(error)
        finally:
            session.close()
        return None

    def _invalidate_scan_index(self, cache: Any) -> None:
        """Drop the memoised scan index for a cache that was written.

        The entry scan caches each input cache's entry summaries
        for the duration of a run. Writing new entries invalidates that
        cache so any later scan observes the update.

        Args:
            cache: Open workflow cache that was written to, or None.
        """
        path = getattr(cache, "db_path", None)
        if path is not None:
            self._scan_index.pop(str(path), None)
