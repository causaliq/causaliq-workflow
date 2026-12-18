"""Workflow run reporting: step counts, summaries and error lines.

The executor records what a run did as nested step results; the CLI
reports those results at the end of a run and whenever a called
workflow returns. Both layers share the counting and formatting rules
here so the totals in the final summary, in a sub-workflow's completion
message and in the error list cannot disagree.

This module has no CLI dependency: it works on the plain result
dictionaries produced by :mod:`causaliq_workflow.workflow.execution`.
"""

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol

from causaliq_workflow.action_metadata import split_action_metadata

if TYPE_CHECKING:  # pragma: no cover
    from datetime import datetime

MAX_REPORTED_ERRORS = 10
"""Maximum number of messages listed in a run's error summary."""

_FAILURE_STATUSES = ("error", "failed")

_COMPARE_VERDICT_FIELDS = {
    "IDENTICAL": "identical",
    "DIFFERENT": "different",
    "NOT_COMPARABLE": "not_comparable",
    "NO_BASELINE": "no_baseline",
    "EXOGENOUS": "exogenous",
}
"""Step counts that each compare verdict feeds."""


class StepLogger(Protocol):
    """Callback receiving one workflow step log event.

    ``depth`` is the workflow nesting depth that produced the event: 0
    for the top-level workflow's own steps and one more for each called
    workflow. ``detail`` carries an optional trailing fragment, such as
    the cumulative counts of a workflow call. ``at`` is the local time at
    which the event was *recorded*: parallel steps buffer their messages
    and release them together, so a sink that stamps the moment of
    delivery would report every line of a block at the same time.

    The extra arguments are keyword-only and optional, so a four argument
    callback keeps working when it accepts keyword arguments.
    """

    def __call__(
        self,
        action_method: str,
        step_name: str,
        status: str,
        matrix_values: dict[str, Any],
        *,
        depth: int = 0,
        detail: str = "",
        at: "datetime | None" = None,
    ) -> None:
        """Report a step status, a call boundary or a call completion."""
        ...


@dataclass
class StepCounts:
    """Aggregated step status counts for a workflow run.

    ``identical_errors`` is a subset of ``identical`` rather than another
    total: it counts the matched outputs whose action recorded an error on
    both runs, so a tally can name them without calling them failures.
    """

    executed: int = 0
    skipped: int = 0
    forced: int = 0
    would_execute: int = 0
    would_skip: int = 0
    failed: int = 0
    identical: int = 0
    identical_errors: int = 0
    different: int = 0
    not_comparable: int = 0
    no_baseline: int = 0
    exogenous: int = 0
    new_entries: int = 0
    errors: list[str] = field(default_factory=list)

    @property
    def total(self) -> int:
        """Return the total number of reported steps."""
        return (
            self.executed
            + self.skipped
            + self.forced
            + self.would_execute
            + self.would_skip
            + self.failed
            + self.identical
            + self.different
            + self.not_comparable
            + self.no_baseline
            + self.exogenous
        )


def format_matrix_values(matrix_values: dict[str, Any]) -> str:
    """Format matrix values as ``' [key=value, ...]'`` (empty when none)."""
    if not matrix_values:
        return ""
    matrix_str = ", ".join(
        f"{key}={value}" for key, value in matrix_values.items()
    )
    return f" [{matrix_str}]"


def format_elapsed(seconds: float) -> str:
    """Format an action's duration as ``'12.4s'``.

    Args:
        seconds: Monotonic wall-clock duration in seconds.

    Returns:
        Duration with one decimal place and a unit suffix.
    """
    return f"{seconds:.1f}s"


def step_error_messages(step_result: dict[str, Any]) -> list[str]:
    """Return the specific error messages a step result recorded.

    The registry flattens an action's result block onto the step result,
    so the error is normally read there. A step that only carries the
    original action metadata still reports it, because the metadata's
    result block is consulted as a fallback. Messages are flattened to a
    single line so a multi-line error cannot break the log format.

    Args:
        step_result: Step result dictionary recorded by the executor.

    Returns:
        Error messages, empty when the step recorded no error detail.
    """
    for block in _error_blocks(step_result):
        messages = _block_error_messages(block)
        if messages:
            return messages
    return []


def _error_blocks(step_result: dict[str, Any]) -> list[dict[str, Any]]:
    """Return the mappings that may hold an action error, in order."""
    blocks = [step_result]
    _, result, _ = split_action_metadata(step_result.get("_action_metadata"))
    if result:
        blocks.append(result)
    return blocks


def _block_error_messages(block: dict[str, Any]) -> list[str]:
    """Return the error messages recorded in one mapping, flattened."""
    errors = block.get("errors")
    if isinstance(errors, list):
        messages = [_single_line(item) for item in errors]
        messages = [message for message in messages if message]
        if messages:
            return messages
    for key in ("error", "reason"):
        value = block.get(key)
        if isinstance(value, str) and value.strip():
            return [_single_line(value)]
    return []


def _single_line(value: Any) -> str:
    """Return a message with all whitespace collapsed to single spaces."""
    if value is None:
        return ""
    return " ".join(str(value).split())


def count_results(results: list[dict[str, Any]], mode: str) -> StepCounts:
    """Aggregate step statuses across job results at every call depth.

    A workflow-call step reports the steps it ran, so those are counted
    in place of the call step itself. The recursion continues through
    nested calls, so the totals describe all the work the run performed.

    Args:
        results: Job results returned by the executor.
        mode: Execution mode used to word dry-run statuses.

    Returns:
        Aggregated counts, including formatted error lines.
    """
    counts = StepCounts()
    for result in results:
        matrix_values = result.get("job", {})
        for name, step in result.get("steps", {}).items():
            _count_step(counts, name, step, mode, matrix_values)
    return counts


def format_summary(counts: StepCounts, mode: str) -> str:
    """Format the completed-steps summary fragment."""
    parts: list[str] = []
    if mode == "dry-run":
        _append_if_positive(parts, counts.would_execute, "would execute")
        _append_if_positive(parts, counts.would_skip, "would skip")
    elif mode == "compare":
        _append_compare_summary(parts, counts)
    else:
        _append_if_positive(parts, counts.executed, "executed")
        _append_if_positive(parts, counts.skipped, "skipped")
        _append_if_positive(parts, counts.forced, "forced")
    _append_if_positive(parts, counts.failed, "failed")
    return ", ".join(parts) if parts else "0 steps"


def _append_compare_summary(parts: list[str], counts: StepCounts) -> None:
    """Append the verdict counts of a compare run."""
    _append_if_positive(parts, counts.identical, _identical_label(counts))
    _append_if_positive(parts, counts.different, "different")
    _append_if_positive(parts, counts.not_comparable, "not comparable")
    _append_if_positive(parts, counts.no_baseline, "without a baseline")
    _append_if_positive(parts, counts.exogenous, "exogenous")
    _append_if_positive(parts, counts.skipped, "skipped")
    _append_if_positive(parts, counts.executed, "executed")


def format_detail(counts: StepCounts) -> str:
    """Format the new-entry detail fragment."""
    if counts.new_entries <= 0:
        return ""
    entries = _pluralise(counts.new_entries, "new entry", "new entries")
    return f" ({entries})"


def format_counts(counts: StepCounts, mode: str) -> str:
    """Format step counts as ``'N steps: <summary>'``.

    Used by a workflow call's completion message, where the total is
    cumulative for the called workflow and its own calls.

    Args:
        counts: Counts for the called workflow's whole subtree.
        mode: Execution mode used to word dry-run statuses.

    Returns:
        Compact description such as ``'6 steps: 3 executed, 3 skipped'``.
    """
    if counts.total == 0:
        return "0 steps"
    return f"{counts.total} steps: {format_summary(counts, mode)}"


def limit_errors(
    messages: list[str], limit: int = MAX_REPORTED_ERRORS
) -> list[str]:
    """Return at most ``limit`` error lines plus an omitted-count note.

    Args:
        messages: Formatted error lines, already indented.
        limit: Maximum number of lines to keep.

    Returns:
        The retained lines, followed by a note such as
        ``'  ... and 5 more errors'`` when lines were dropped.
    """
    if len(messages) <= limit:
        return list(messages)
    remaining = len(messages) - limit
    note = _pluralise(remaining, "more error", "more errors")
    return [*messages[:limit], f"  ... and {note}"]


def _count_step(
    counts: StepCounts,
    step_name: str,
    step_result: dict[str, Any],
    mode: str,
    matrix_values: dict[str, Any],
) -> None:
    """Fold one step result into the aggregate counts."""
    if step_result.get("workflow"):
        _count_called_steps(counts, step_result, mode)
        return
    _count_by_status(counts, step_name, step_result, mode, matrix_values)


def _count_called_steps(
    counts: StepCounts,
    step_result: dict[str, Any],
    mode: str,
) -> None:
    """Count a called workflow's steps in place of the call step."""
    for nested in step_result.get("steps", []):
        _count_step(
            counts,
            str(nested.get("name", "")),
            nested,
            mode,
            nested.get("matrix_values", {}),
        )


def _count_by_status(
    counts: StepCounts,
    step_name: str,
    step_result: dict[str, Any],
    mode: str,
    matrix_values: dict[str, Any],
) -> None:
    """Fold one action step's status into the aggregate counts."""
    status = step_result.get("status", "unknown")
    if status == "success":
        _count_success(counts, mode, step_result)
        return
    if _count_preview(counts, status):
        return
    if mode == "compare" and _verdict_name(step_result):
        _count_verdict(counts, step_result, recorded_error=True)
        return
    if status in _FAILURE_STATUSES:
        _count_failure(counts, step_name, step_result, matrix_values)


def _count_preview(counts: StepCounts, status: str) -> bool:
    """Fold a skipped or dry-run step, returning whether it was one.

    A step that never ran has no verdict to count, so these statuses are
    reported as they are in every mode.
    """
    if status == "skipped":
        counts.skipped += 1
        return True
    if status == "would_execute":
        _count_would_execute(counts)
        return True
    if status == "would_skip":
        counts.would_skip += 1
        return True
    return False


def _count_success(
    counts: StepCounts,
    mode: str,
    step_result: dict[str, Any],
) -> None:
    """Fold a successful step result into the counts."""
    if mode == "compare":
        _count_verdict(counts, step_result, recorded_error=False)
        return
    if mode == "force":
        counts.forced += 1
    else:
        counts.executed += 1
    counts.new_entries += 1


def _count_verdict(
    counts: StepCounts,
    step_result: dict[str, Any],
    recorded_error: bool,
) -> None:
    """Fold a compared step into the counts, by its verdict.

    A step whose action recorded an error still has a verdict, because the
    failure is a cache entry that compare reads like any other. Counting it
    by that verdict, and naming a matched one, is what stops a reproduced
    error from reading as a failure of this run.
    """
    name = _verdict_name(step_result) or "EXECUTED"
    field_name = _COMPARE_VERDICT_FIELDS.get(name, "executed")
    setattr(counts, field_name, getattr(counts, field_name) + 1)
    if recorded_error and field_name == "identical":
        counts.identical_errors += 1


def _verdict_name(step_result: dict[str, Any]) -> str | None:
    """Return the verdict a step recorded, if it recorded one.

    A run's own step result carries the comparison object; a called
    workflow's steps are summarised by value, so the verdict travels as its
    name. Reading both keeps a tally correct at every call depth.
    """
    comparison = step_result.get("comparison")
    if comparison is not None:
        return str(comparison.verdict.name)
    recorded = step_result.get("verdict")
    return recorded if isinstance(recorded, str) else None


def _count_would_execute(counts: StepCounts) -> None:
    """Fold a dry-run would-execute step into the counts."""
    counts.would_execute += 1
    counts.new_entries += 1


def _count_failure(
    counts: StepCounts,
    step_name: str,
    step_result: dict[str, Any],
    matrix_values: dict[str, Any],
) -> None:
    """Fold a failed step result and its messages into the counts."""
    counts.failed += 1
    messages = step_error_messages(step_result) or ["failed"]
    matrix_part = format_matrix_values(matrix_values)
    for message in messages:
        counts.errors.append(f"  {step_name}{matrix_part}: {message}")


def _identical_label(counts: StepCounts) -> str:
    """Return the label for matched outputs, naming recorded errors.

    A step whose action recorded an error can still match the baseline: the
    action could not process its input on either run. Naming that count
    keeps the tally complete without calling a matched output a failure.
    """
    if counts.identical_errors <= 0:
        return "identical"
    return f"identical ({counts.identical_errors} recording an error)"


def _append_if_positive(parts: list[str], count: int, label: str) -> None:
    """Append 'N label' to parts when the count is positive."""
    if count > 0:
        parts.append(f"{count} {label}")


def _pluralise(count: int, singular: str, plural: str) -> str:
    """Return 'N singular' or 'N plural' depending on the count."""
    return f"{count} {singular if count == 1 else plural}"
