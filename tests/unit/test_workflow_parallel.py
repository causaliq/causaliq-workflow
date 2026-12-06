"""Unit tests for parallel job execution, log grouping and cache writes."""

import threading
import time
from typing import Any, Callable

import pytest

from causaliq_workflow.workflow import WorkflowExecutor
from causaliq_workflow.workflow.parallel import (
    cache_write_lock,
    job_batches,
    run_tasks,
)
from causaliq_workflow.workflow.step_log import StepLogHub


def _executor(provider: Any, name: str, threads: int = 1) -> WorkflowExecutor:
    """Return an executor with a mock provider registered."""
    executor = WorkflowExecutor(threads=threads)
    executor.action_registry._actions[name] = provider
    return executor


def _task(index: int, order: list[int]) -> Callable[[], int]:
    """Return a task that records its index and returns it."""

    def run() -> int:
        order.append(index)
        return index

    return run


def _matrix_workflow(
    datasets: list[str],
    steps: list[str],
    provider: str = "recording-provider",
) -> dict[str, Any]:
    """Return a workflow with one step per name, tagging each job."""
    return {
        "matrix": {"dataset": datasets},
        "steps": [
            {
                "name": name,
                "uses": provider,
                "with": {
                    "action": "go",
                    "step": name,
                    "tag": "{{dataset}}",
                },
            }
            for name in steps
        ],
    }


def _recorder(
    log: list[tuple[str, dict[str, Any]]],
) -> Callable[..., None]:
    """Return a step logger that records the status and matrix values."""

    def logger(
        action_method: str,
        step_name: str,
        status: str,
        matrix_values: dict[str, Any],
        *,
        depth: int = 0,
        detail: str = "",
        at: Any = None,
    ) -> None:
        log.append((status, dict(matrix_values)))

    return logger


# Jobs are shared between workers round-robin.
@pytest.mark.parametrize(
    "count, threads, expected",
    [
        (0, 2, [[], []]),
        (1, 1, [[0]]),
        (4, 2, [[0, 2], [1, 3]]),
        (5, 3, [[0, 3], [1, 4], [2]]),
        (2, 4, [[0], [1], [], []]),
    ],
)
def test_job_batches_round_robin(
    count: int, threads: int, expected: list[list[int]]
) -> None:
    assert job_batches(count, threads) == expected


# A single worker runs the tasks in order in the calling thread.
def test_run_tasks_serial_keeps_order() -> None:
    order: list[int] = []
    tasks = [_task(index, order) for index in range(3)]

    assert run_tasks(tasks, 1) == [0, 1, 2]
    assert order == [0, 1, 2]


# Results keep task order when the tasks finish in another order.
def test_run_tasks_returns_results_in_task_order() -> None:
    def slow(index: int) -> Callable[[], int]:
        def run() -> int:
            time.sleep(0.05 * (3 - index))
            return index

        return run

    tasks = [slow(index) for index in range(3)]

    assert run_tasks(tasks, 3) == [0, 1, 2]


# Two workers run two tasks at the same time.
def test_run_tasks_runs_tasks_concurrently() -> None:
    barrier = threading.Barrier(2, timeout=20)

    def rendezvous() -> str:
        barrier.wait()
        return "done"

    assert run_tasks([rendezvous, rendezvous], 2) == ["done", "done"]


# More workers than tasks leaves the spare workers with nothing to do.
def test_run_tasks_more_workers_than_tasks() -> None:
    assert run_tasks([lambda: "a", lambda: "b"], 4) == ["a", "b"]


# A worker stops before starting a job once another worker has failed.
def test_run_batch_stops_when_another_worker_failed() -> None:
    from causaliq_workflow.workflow.parallel import _run_batch

    stop = threading.Event()
    stop.set()
    called: list[int] = []
    results: list[Any] = [None]

    _run_batch(
        [lambda: called.append(1)],
        [0],
        results,
        stop,
        [],
        threading.Lock(),
    )

    assert called == []
    assert results == [None]


# Releasing a group with no messages writes nothing.
def test_step_log_release_of_empty_group_is_silent() -> None:
    events: list[tuple[str, dict[str, Any]]] = []
    hub = StepLogHub(_recorder(events))

    hub.flush(hub.group())

    assert events == []


def test_run_tasks_raises_lowest_failed_job() -> None:
    def fail(message: str) -> Callable[[], None]:
        def run() -> None:
            raise ValueError(message)

        return run

    def succeed() -> str:
        return "ok"

    tasks = [fail("first"), fail("second"), succeed, succeed]

    with pytest.raises(ValueError, match="first"):
        run_tasks(tasks, 2)


# One cache path serialises its writers.
def test_cache_write_lock_serialises_one_path() -> None:
    order: list[str] = []
    entered = threading.Event()
    release = threading.Event()

    def first() -> None:
        with cache_write_lock("shared.db"):
            entered.set()
            order.append("first-in")
            release.wait(timeout=20)
            order.append("first-out")

    def second() -> None:
        entered.wait(timeout=20)
        with cache_write_lock("shared.db"):
            order.append("second-in")

    workers = [threading.Thread(target=first), threading.Thread(target=second)]
    for worker in workers:
        worker.start()
    release.set()
    for worker in workers:
        worker.join(timeout=20)

    assert order.index("second-in") > order.index("first-out")


# Different cache paths do not wait for each other.
def test_cache_write_lock_keeps_paths_independent() -> None:
    done = threading.Event()

    def write_other() -> None:
        with cache_write_lock("other.db"):
            done.set()

    worker = threading.Thread(target=write_other)
    with cache_write_lock("mine.db"):
        worker.start()
        assert done.wait(timeout=20) is True
    worker.join(timeout=20)


# A log group holds its messages until it is released.
def test_step_log_group_buffers_until_release() -> None:
    events: list[tuple[str, dict[str, Any]]] = []
    hub = StepLogHub(_recorder(events))
    group = hub.group()

    group("provider", "step", "RUNNING", {"dataset": "asia"})
    assert events == []

    hub.flush(group)
    assert events == [("RUNNING", {"dataset": "asia"})]


# A released group keeps the order, depth and detail of its messages.
def test_step_log_group_releases_in_order() -> None:
    seen: list[tuple[str, int, str]] = []

    def logger(
        action_method: str,
        step_name: str,
        status: str,
        matrix_values: dict[str, Any],
        *,
        depth: int = 0,
        detail: str = "",
        at: Any = None,
    ) -> None:
        seen.append((status, depth, detail))

    hub = StepLogHub(logger)
    group = hub.group()
    group("provider", "step", "RUNNING", {})
    group("provider", "step", "EXECUTED", {}, depth=1, detail="1.0s")

    hub.flush(group)

    assert seen == [("RUNNING", 0, ""), ("EXECUTED", 1, "1.0s")]


# A called workflow releases its block into the calling step's group.
def test_step_log_nested_group_releases_into_parent() -> None:
    events: list[tuple[str, dict[str, Any]]] = []
    hub = StepLogHub(_recorder(events))
    parent = hub.group()
    child_hub = StepLogHub(parent)
    child = child_hub.group()

    parent("provider", "call", "CALLING", {})
    child("provider", "inner", "EXECUTED", {})
    child_hub.flush(child)
    parent("provider", "call", "COMPLETED", {})

    assert events == []

    hub.flush(parent)

    assert [status for status, _ in events] == [
        "CALLING",
        "EXECUTED",
        "COMPLETED",
    ]


# Every job finishes a step before the next step starts.
def test_steps_run_across_the_matrix_before_the_next_step() -> None:
    events: list[tuple[str, Any]] = []

    class Provider:
        name = "recording-provider"
        action_patterns = {}  # type: dict[str, Any]

        def run(self, action: str, parameters: dict, **kwargs: Any) -> Any:
            events.append((parameters["step"], parameters["tag"]))
            return ("success", {}, [])

        def get_action_schema(self, action: str) -> dict:
            return {}

    executor = _executor(Provider, "recording-provider")
    workflow = _matrix_workflow(["asia", "cancer"], ["first", "second"])

    executor.execute_workflow(workflow, mode="run")

    assert events == [
        ("first", "asia"),
        ("first", "cancer"),
        ("second", "asia"),
        ("second", "cancer"),
    ]


# Results keep matrix order when the jobs finish in another order.
def test_parallel_results_keep_matrix_order() -> None:
    class SlowAction:
        name = "slow-provider"
        action_patterns = {}  # type: dict[str, Any]

        def run(self, action: str, parameters: dict, **kwargs: Any) -> Any:
            if parameters["tag"] == "asia":
                time.sleep(0.3)
            return ("success", {}, [])

        def get_action_schema(self, action: str) -> dict:
            return {}

    executor = _executor(SlowAction, "slow-provider", threads=2)
    workflow = _matrix_workflow(
        ["asia", "cancer"], ["produce"], "slow-provider"
    )

    results = executor.execute_workflow(workflow, mode="run")

    assert [result["job"]["dataset"] for result in results] == [
        "asia",
        "cancer",
    ]


# Two matrix jobs of one step run at the same time.
def test_parallel_jobs_run_concurrently() -> None:
    barrier = threading.Barrier(2, timeout=20)

    class BarrierAction:
        name = "barrier-provider"
        action_patterns = {}  # type: dict[str, Any]

        def run(self, action: str, parameters: dict, **kwargs: Any) -> Any:
            barrier.wait()
            return ("success", {}, [])

        def get_action_schema(self, action: str) -> dict:
            return {}

    executor = _executor(BarrierAction, "barrier-provider", threads=2)
    workflow = _matrix_workflow(
        ["asia", "cancer"], ["produce"], "barrier-provider"
    )

    results = executor.execute_workflow(workflow, mode="run")

    assert len(results) == 2


# Each job's messages are released together when jobs run in parallel.
def test_parallel_log_groups_stay_together() -> None:
    events: list[tuple[str, dict[str, Any]]] = []

    class QuietAction:
        name = "quiet-provider"
        action_patterns = {}  # type: dict[str, Any]

        def run(self, action: str, parameters: dict, **kwargs: Any) -> Any:
            return ("success", {}, [])

        def get_action_schema(self, action: str) -> dict:
            return {}

    executor = _executor(QuietAction, "quiet-provider", threads=2)
    workflow = _matrix_workflow(
        ["asia", "cancer"], ["produce"], "quiet-provider"
    )

    executor.execute_workflow(
        workflow, mode="run", step_logger=_recorder(events)
    )

    tags = [values.get("dataset") for _, values in events]
    assert tags[0] == tags[1]
    assert tags[2] == tags[3]
    assert {tags[0], tags[2]} == {"asia", "cancer"}


# A non-positive worker count is rejected.
@pytest.mark.parametrize("threads", [0, -1])
def test_executor_rejects_non_positive_threads(threads: int) -> None:
    with pytest.raises(ValueError, match="positive integer"):
        WorkflowExecutor(threads=threads)


# A thread count of one is the default.
def test_executor_threads_default_to_one() -> None:
    assert WorkflowExecutor().threads == 1


# Dry runs and single-job steps use a single worker.
@pytest.mark.parametrize(
    "mode, jobs, threads, expected",
    [
        ("dry-run", 4, 4, 1),
        ("run", 1, 4, 1),
        ("run", 4, 4, 4),
        ("force", 4, 2, 2),
    ],
)
def test_step_threads(
    mode: str, jobs: int, threads: int, expected: int
) -> None:
    executor = WorkflowExecutor(threads=threads)

    assert executor._step_threads(mode, jobs) == expected


# The limiter admits exactly the number of actions it was asked for.
@pytest.mark.parametrize("threads", [1, 2, 3])
def test_action_limiter_admits_the_requested_threads(threads: int) -> None:
    from causaliq_workflow.workflow.parallel import ActionLimiter

    limiter = ActionLimiter(threads)
    barrier = threading.Barrier(threads, timeout=20)

    def act() -> None:
        with limiter.slot():
            barrier.wait()

    tasks = [act for _ in range(threads)]
    run_tasks(tasks, threads)


# The limiter refuses a third action when two were requested.
def test_action_limiter_caps_concurrent_actions() -> None:
    from causaliq_workflow.workflow.parallel import ActionLimiter

    limiter = ActionLimiter(2)
    lock = threading.Lock()
    active = 0
    peak = 0

    def act() -> None:
        nonlocal active, peak
        with limiter.slot():
            with lock:
                active += 1
                peak = max(peak, active)
            time.sleep(0.02)
            with lock:
                active -= 1

    run_tasks([act for _ in range(6)], 6)

    assert peak == 2


# An action that starts nested work reuses its own slot.
def test_action_limiter_shares_its_slot_when_reentered() -> None:
    from causaliq_workflow.workflow.parallel import ActionLimiter

    limiter = ActionLimiter(1)
    done = threading.Event()

    def nested() -> None:
        with limiter.slot():
            with limiter.slot():
                done.set()

    worker = threading.Thread(target=nested, daemon=True)
    worker.start()

    assert done.wait(timeout=20) is True
    worker.join(timeout=20)
    assert not worker.is_alive()


# A slot is released even when the action raises.
def test_action_limiter_releases_its_slot_after_an_error() -> None:
    from causaliq_workflow.workflow.parallel import ActionLimiter

    limiter = ActionLimiter(1)

    def failing() -> None:
        with limiter.slot():
            raise ValueError("boom")

    def following() -> str:
        with limiter.slot():
            return "ran"

    with pytest.raises(ValueError, match="boom"):
        run_tasks([failing], 1)

    # A leaked slot would block this for ever.
    assert run_tasks([following], 1) == ["ran"]


# A log group stamps each message when it arrives, not when it is released.
def test_step_log_stamps_each_message_as_it_arrives() -> None:
    moments: list[Any] = []

    def logger(
        action_method: str,
        step_name: str,
        status: str,
        matrix_values: dict[str, Any],
        *,
        depth: int = 0,
        detail: str = "",
        at: Any = None,
    ) -> None:
        moments.append(at)

    hub = StepLogHub(logger)
    group = hub.group()
    group("provider", "step", "RUNNING", {})
    time.sleep(0.2)
    group("provider", "step", "EXECUTED", {})

    hub.flush(group)

    first, second = moments
    assert first is not None
    assert second is not None
    assert (second - first).total_seconds() >= 0.15


# Another thread waits while the only slot is held.
def test_action_limiter_makes_another_thread_wait() -> None:
    from causaliq_workflow.workflow.parallel import ActionLimiter

    limiter = ActionLimiter(1)
    entered = threading.Event()

    def act() -> None:
        with limiter.slot():
            entered.set()

    worker = threading.Thread(target=act, daemon=True)
    with limiter.slot():
        worker.start()
        assert entered.wait(timeout=0.2) is False
    worker.join(timeout=20)

    assert entered.is_set() is True
