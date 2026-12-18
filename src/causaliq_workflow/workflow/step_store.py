"""Cache writes and step completion logging for workflow execution.

The store mixin owns every write to the open workflow cache, plus the
completion log line, so the execution and step-runner mixins stay within
the module and method limits.
"""

from contextlib import contextmanager
from threading import Lock
from typing import TYPE_CHECKING, Any, Iterator

from causaliq_workflow.action_metadata import split_action_metadata
from causaliq_workflow.compare.report import OutputComparison
from causaliq_workflow.reporting import (
    format_elapsed,
    step_error_messages,
)
from causaliq_workflow.workflow._base import WorkflowExecutorBase
from causaliq_workflow.workflow.job_state import _JobState
from causaliq_workflow.workflow.parallel import cache_write_lock
from causaliq_workflow.workflow.provenance import (
    build_result_metadata,
    collect_environment,
)

if TYPE_CHECKING:  # pragma: no cover
    from causaliq_workflow.cache import WorkflowCache

_ENVIRONMENT_LOCK = Lock()
"""Serialises the run environment collection shared by all executors."""


class StepStoreMixin(WorkflowExecutorBase):
    """Storing step results and failures for WorkflowExecutor."""

    def _get_environment(self) -> dict[str, Any] | None:
        """Return the run environment, collecting it at most once."""
        with _ENVIRONMENT_LOCK:
            if not getattr(self, "_environment_ready", False):
                self._environment = collect_environment()
                self._environment_ready = True
            return self._environment

    def _store_step_result(
        self,
        state: _JobState,
        step_result: dict[str, Any],
        provenance: dict[str, Any],
    ) -> None:
        """Store a step result to the open cache when appropriate.

        Successful actions store their single typed object. Actions that
        return an "error" status record provenance only (status and failure
        reason), replacing any prior entry for the key so the latest run
        wins and the failure is exported as _meta.json.
        """
        cache = state.context.cache
        if cache is None:
            return

        if step_result.get("status") == "error":
            self._store_failure(state, cache, step_result, provenance)
            return

        successful = step_result.get(
            "status"
        ) == "success" and step_result.get("objects")
        if not successful:
            return

        self._store_action_result(state, cache, step_result, provenance)

    def _store_failure(
        self,
        state: _JobState,
        cache: "WorkflowCache",
        step_result: dict[str, Any],
        provenance: dict[str, Any],
    ) -> None:
        """Record a failed step as provenance only.

        Failure entries hold no object, so the cache type is pinned only
        when it is already known: a failed first write leaves the cache
        unpinned for the next successful write to declare the type.
        """
        metadata = build_result_metadata(provenance, step_result)
        with _open_writer(cache) as writer:
            writer.put_failure(
                state.context.matrix_values,
                metadata,
                matrix_key_order=list(state.context.matrix.keys()),
            )
        self._invalidate_scan_index(cache)

    def _store_action_result(
        self,
        state: _JobState,
        cache: "WorkflowCache",
        step_result: dict[str, Any],
        provenance: dict[str, Any],
    ) -> None:
        """Write a step result (objects and metadata) to the open cache."""
        from causaliq_workflow.cache import store_action_result

        metadata = build_result_metadata(provenance, step_result)
        with _open_writer(cache) as writer:
            store_action_result(
                cache=writer,
                context=state.context,
                metadata=metadata,
                objects=step_result.get("objects", []),
                matrix_key_order=list(state.context.matrix.keys()),
            )
        self._invalidate_scan_index(cache)

    def _log_step_completion(
        self,
        state: _JobState,
        step_name: str,
        resolved_inputs: dict[str, Any],
        step_result: dict[str, Any],
        provenance: dict[str, Any],
    ) -> None:
        """Log a step's completion status when a step logger is present."""
        if not state.step_logger:
            return

        action_method = resolved_inputs.get("action", "default")
        state.step_logger(
            action_method,
            step_name,
            _completion_status(state, step_result),
            state.context.matrix_values,
            depth=state.depth,
            detail=_completion_detail(provenance, step_result),
        )


def _completion_detail(
    provenance: dict[str, Any],
    step_result: dict[str, Any],
) -> str:
    """Return the elapsed time, plus an error for a failed step."""
    elapsed = format_elapsed(float(provenance["elapsed"]))
    if step_result.get("status") not in ("error", "failed"):
        return elapsed
    errors = step_error_messages(step_result)
    if not errors:
        return elapsed
    return f"{elapsed}: {'; '.join(errors)}"


def _completion_status(state: _JobState, step_result: dict[str, Any]) -> str:
    """Return the reported status of a finished step."""
    status = step_result.get("status", "unknown")
    if status == "success":
        return _success_status(state, step_result)
    if status == "skipped":
        return "SKIPPED"
    return _failed_status(step_result)


def _success_status(state: _JobState, step_result: dict[str, Any]) -> str:
    """Return the status a successful step reports for its mode."""
    comparison = step_result.get("comparison")
    if isinstance(comparison, OutputComparison):
        return comparison.verdict.name
    return "FORCED" if state.context.mode == "force" else "EXECUTED"


def _failed_status(step_result: dict[str, Any]) -> str:
    """Return the status of a failed step, naming its verdict when it has one.

    A compare run records a verdict for a failed step too: the failure is a
    cache entry that compare reads like any other. When that verdict matched
    the baseline the step carries no evidence of a regression — the action
    could not process its input on either run — so the verdict is reported
    with the action's own status as a marker. A failed step with no verdict
    was never compared, and still says so.
    """
    comparison = step_result.get("comparison")
    if not isinstance(comparison, OutputComparison):
        return "FAILED"
    return f"{comparison.verdict.name} ({_recorded_status(step_result)})"


def _recorded_status(step_result: dict[str, Any]) -> str:
    """Return the status the action recorded, or the step's own status."""
    _, result, _ = split_action_metadata(step_result.get("_action_metadata"))
    recorded = result.get("status")
    if isinstance(recorded, str) and recorded:
        return recorded
    return str(step_result.get("status", "unknown"))


@contextmanager
def _open_writer(cache: "WorkflowCache") -> Iterator["WorkflowCache"]:
    """Open a fresh connection for one cache write, under its write lock.

    A connection opened before a long-running action holds a token
    dictionary and a copy of the reserved configuration entry taken at
    that moment. Two jobs writing the same cache would then each try to
    create the same token, which the dictionary rejects as a duplicate,
    and would each rewrite the configuration from their own read. Writing
    through a connection opened under the cache's lock closes both
    windows, while the action itself still runs outside it.

    Args:
        cache: Open cache the step writes to, used for its path.

    Yields:
        A newly opened cache connection for the write.
    """
    from causaliq_workflow.cache import WorkflowCache

    with cache_write_lock(cache.db_path):
        with WorkflowCache(cache.db_path) as writer:
            yield writer
