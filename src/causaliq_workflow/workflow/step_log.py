"""Coherent step-log groups for parallel job execution.

A workflow step fans out over its matrix jobs, so several jobs report
progress at the same time. Line-by-line locking would still interleave
whole lines from different jobs and make the log unreadable, so each
job-step buffers its messages and releases them in one block the moment
that job-step finishes. A failed step releases its block too, because
the release happens in a ``finally``.

A called workflow buffers into the calling step's block, so a workflow
call reads as one ``CALLING`` ... child steps ... ``COMPLETED`` group.
"""

from dataclasses import dataclass
from datetime import datetime
from threading import Lock
from typing import Any, Iterable

from causaliq_workflow.reporting import StepLogger


@dataclass(frozen=True)
class _StepEvent:
    """One buffered step-log message, stamped when it was recorded."""

    action_method: str
    step_name: str
    status: str
    matrix_values: dict[str, Any]
    depth: int
    detail: str
    at: datetime


class StepLogBuffer:
    """Buffer the messages of one job-step and release them together.

    The buffer is callable, so it satisfies :class:`StepLogger` and can
    replace the logger for the duration of one job-step.
    """

    def __init__(self) -> None:
        """Initialise an empty buffer."""
        self._lock = Lock()
        self._events: list[_StepEvent] = []

    def __call__(
        self,
        action_method: str,
        step_name: str,
        status: str,
        matrix_values: dict[str, Any],
        *,
        depth: int = 0,
        detail: str = "",
        at: datetime | None = None,
    ) -> None:
        """Record one message for the group, stamped as it arrives."""
        event = _StepEvent(
            action_method,
            step_name,
            status,
            matrix_values,
            depth,
            detail,
            at or datetime.now(),
        )
        with self._lock:
            self._events.append(event)

    def release(self) -> list[_StepEvent]:
        """Return the buffered messages and empty the buffer."""
        with self._lock:
            events, self._events = self._events, []
            return events

    def emit_all(self, events: Iterable[_StepEvent]) -> None:
        """Append a whole block of messages to the buffer."""
        with self._lock:
            self._events.extend(events)


class StepLogHub:
    """Hand out step-log buffers and flush them without interleaving.

    The hub serialises every release, so the blocks of two jobs running
    in parallel never mix. Its sink is either the run's logger or the
    buffer of the calling step, which is how a called workflow's block
    nests inside the call that produced it.
    """

    def __init__(self, sink: "StepLogger | StepLogBuffer") -> None:
        """Initialise the hub over the sink that receives the blocks."""
        self._sink = sink
        self._lock = Lock()

    def group(self) -> StepLogBuffer:
        """Return a new buffer for one job-step."""
        return StepLogBuffer()

    def flush(self, group: StepLogBuffer) -> None:
        """Release a group onto the sink as one uninterrupted block."""
        events = group.release()
        if not events:
            return
        with self._lock:
            self._emit(events)

    def _emit(self, events: list[_StepEvent]) -> None:
        """Write one block to the sink, nested or final."""
        if isinstance(self._sink, StepLogBuffer):
            self._sink.emit_all(events)
            return
        for event in events:
            self._sink(
                event.action_method,
                event.step_name,
                event.status,
                event.matrix_values,
                depth=event.depth,
                detail=event.detail,
                at=event.at,
            )
