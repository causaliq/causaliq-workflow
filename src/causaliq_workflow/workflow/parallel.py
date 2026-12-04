"""Round-robin job dispatch for parallel step execution.

One workflow step fans out over its matrix jobs. The jobs are shared
between the available workers round-robin, so each worker receives the
same number of jobs, plus one more for the earlier workers when the
count does not divide evenly. A later cost model can replace the index
arithmetic with a duration estimate without changing the caller.

A failed job stops its worker at the next job boundary and the error is
re-raised once the workers have returned, so a parallel step reports the
same exception a serial step would.

A workflow that calls another runs the callee on the calling worker, so
each nesting level adds a pool of its own. ``ActionLimiter`` therefore
caps the number of *actions* running at once across every level, which
is what the requested thread count is meant to describe: the number of
threads doing real work, whatever the workflow depth.
"""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import BoundedSemaphore, Event, Lock, local
from typing import Callable, Iterator, Sequence, TypeVar, cast

T = TypeVar("T")

_WRITE_LOCKS: dict[str, Lock] = {}
"""Per-cache-file write locks, created on first use."""

_WRITE_LOCKS_GUARD = Lock()
"""Protects the write-lock registry itself."""


class ActionLimiter:
    """Cap how many actions run at once, across every nesting level.

    A slot is held only while an action itself runs, never while a step
    waits for a sub-workflow or skips, so a blocked caller cannot starve
    the work it is waiting for.

    A thread that already holds a slot takes another without waiting, so
    an action that starts nested work cannot deadlock against the cap.
    """

    def __init__(self, threads: int) -> None:
        """Allow up to ``threads`` actions to run at the same time."""
        self._slots = BoundedSemaphore(max(threads, 1))
        self._local = local()

    @contextmanager
    def slot(self) -> Iterator[None]:
        """Hold one admission slot for the duration of an action.

        Yields:
            None, while the slot is held.
        """
        depth = getattr(self._local, "depth", 0)
        if depth == 0:
            self._slots.acquire()
        self._local.depth = depth + 1
        try:
            yield
        finally:
            self._local.depth = depth
            if depth == 0:
                self._slots.release()


def job_batches(count: int, threads: int) -> list[list[int]]:
    """Share job indices between workers round-robin.

    Args:
        count: Number of jobs to dispatch.
        threads: Number of workers available.

    Returns:
        One list of job indices per worker, in dispatch order.

    Examples:
        >>> job_batches(5, 3)
        [[0, 3], [1, 4], [2]]
    """
    batches: list[list[int]] = [[] for _ in range(max(threads, 1))]
    for index in range(count):
        batches[index % len(batches)].append(index)
    return batches


def run_tasks(tasks: Sequence[Callable[[], T]], threads: int) -> list[T]:
    """Run tasks round-robin over the available workers.

    A single worker runs the tasks in order in the calling thread, so a
    workflow without threads behaves exactly as it did before.

    Args:
        tasks: Zero-argument callables to run, each writing its own
            result.
        threads: Maximum number of tasks to run at once.

    Returns:
        The task results, in task order.

    Raises:
        BaseException: The error raised by the first failed task that a
            worker reached.
    """
    if threads <= 1 or len(tasks) <= 1:
        return [task() for task in tasks]
    return _run_batches(tasks, threads)


def _run_batches(tasks: Sequence[Callable[[], T]], threads: int) -> list[T]:
    """Run task batches in a thread pool and collect their results."""
    results: list[T | None] = [None] * len(tasks)
    stop = Event()
    errors: list[tuple[int, BaseException]] = []
    lock = Lock()
    pool = ThreadPoolExecutor(max_workers=threads)
    try:
        futures = [
            pool.submit(_run_batch, tasks, batch, results, stop, errors, lock)
            for batch in job_batches(len(tasks), threads)
            if batch
        ]
        for future in futures:
            future.result()
    finally:
        stop.set()
        pool.shutdown(wait=True)
    _raise_first_error(errors)
    return cast(list[T], results)


def _run_batch(
    tasks: Sequence[Callable[[], T]],
    batch: list[int],
    results: list[T | None],
    stop: Event,
    errors: list[tuple[int, BaseException]],
    lock: Lock,
) -> None:
    """Run one worker's share of the jobs, stopping at the first error."""
    for index in batch:
        if stop.is_set():
            return
        _run_one(tasks, index, results, stop, errors, lock)


def _run_one(
    tasks: Sequence[Callable[[], T]],
    index: int,
    results: list[T | None],
    stop: Event,
    errors: list[tuple[int, BaseException]],
    lock: Lock,
) -> None:
    """Run one job, recording a failure so the other workers stop."""
    try:
        results[index] = tasks[index]()
    except BaseException as exc:  # noqa: B036 - re-raised by caller
        _record_failure(index, exc, stop, errors, lock)


def _record_failure(
    index: int,
    error: BaseException,
    stop: Event,
    errors: list[tuple[int, BaseException]],
    lock: Lock,
) -> None:
    """Record a failed job under the shared lock and stop the workers."""
    with lock:
        errors.append((index, error))
    stop.set()


def _raise_first_error(errors: list[tuple[int, BaseException]]) -> None:
    """Re-raise the error of the lowest-numbered failed job, if any."""
    if not errors:
        return
    raise min(errors, key=lambda item: item[0])[1]


@contextmanager
def cache_write_lock(path: str | None) -> Iterator[None]:
    """Serialise writes to one cache file between the workers of a run.

    Two connections writing the same cache at once can each try to
    create the same token, which the cache's token dictionary rejects as
    a duplicate, and each rewrites the reserved configuration entry from
    its own read, so the last writer would win. Holding this lock makes
    those windows exclusive; the action that produced the result runs
    outside it, so only the store itself is serialised.

    Args:
        path: Cache file being written, or None when unknown.

    Yields:
        None, while the lock for the cache file is held.
    """
    with _WRITE_LOCKS_GUARD:
        lock = _WRITE_LOCKS.setdefault(str(path), Lock())
    with lock:
        yield
