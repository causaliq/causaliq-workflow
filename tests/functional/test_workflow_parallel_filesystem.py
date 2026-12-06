"""Functional tests for parallel execution with real files and caches."""

import threading
import time
from typing import Any, Callable

import pytest
import test_action  # noqa: F401
from click.testing import CliRunner

from causaliq_workflow.cli import cli
from causaliq_workflow.workflow import WorkflowExecutor

_CHILD_YAML = """matrix:
  dataset: [asia, cancer]
steps:
  - name: learn-{{dataset}}
    uses: record-provider
    with:
      action: go
      tag: "{{dataset}}"
"""

_PARENT_YAML = """steps:
  - name: call-child
    uses: ./child.yml
"""

_NESTED_CHILD_YAML = """tag: null
matrix:
  seed: [0, 1]
steps:
  - name: work-{{seed}}
    uses: peak-provider
    with:
      action: go
      tag: "{{tag}}"
"""

_NESTED_PARENT_YAML = """matrix:
  dataset: [a, b]
steps:
  - name: call-child
    uses: ./child.yml
    with:
      tag: "{{dataset}}"
"""

_LEAF_YAML = """tag: null
card: null
steps:
  - name: work-{{card}}
    uses: peak-provider
    with:
      action: go
      tag: "{{tag}}"
      card: "{{card}}"
"""

_MIDDLE_YAML = """tag: null
matrix:
  seed: [0, 1]
steps:
  - name: call-leaf-{{seed}}
    uses: ./leaf.yml
    with:
      tag: "{{tag}}"
      card: "{{seed}}"
"""

_GRANDPARENT_YAML = """matrix:
  dataset: [a, b]
steps:
  - name: call-middle
    uses: ./middle.yml
    with:
      tag: "{{dataset}}"
"""


class _ObjectAction:
    """Provider that writes one object per call, tagged by its job."""

    name = "object-provider"
    action_patterns = {}  # type: dict[str, Any]

    def run(self, action: str, parameters: dict, **kwargs: Any) -> Any:
        """Return the job's tag as the stored object content."""
        objects = [
            {
                "type": "graph",
                "format": "json",
                "content": parameters["tag"],
                "action": "go",
            }
        ]
        return ("success", {}, objects)

    def get_action_schema(self, action: str) -> dict:
        """Return an empty schema."""
        return {}


# Parallel jobs each write their own entry to one cache.
def test_parallel_jobs_write_one_entry_per_key(
    tmp_path: pytest.TempPathFactory,
) -> None:
    from causaliq_workflow.cache import WorkflowCache

    cache_path = tmp_path / "graphs.db"  # type: ignore[operator]

    executor = WorkflowExecutor(threads=4)
    executor.action_registry._actions["object-provider"] = _ObjectAction
    workflow: dict[str, Any] = {
        "matrix": {"dataset": ["a", "b", "c", "d"]},
        "steps": [
            {
                "name": "produce",
                "uses": "object-provider",
                "with": {
                    "action": "go",
                    "tag": "{{dataset}}",
                    "output": str(cache_path),
                },
            }
        ],
    }

    results = executor.execute_workflow(workflow, mode="run")

    assert len(results) == 4
    with WorkflowCache(cache_path) as cache:
        stored = sorted(
            entry["matrix_values"]["dataset"] for entry in cache.list_entries()
        )
        entry = cache.get({"dataset": "a"})
    assert stored == ["a", "b", "c", "d"]
    assert entry is not None
    assert entry.objects["graph"].content == "a"


# A called workflow runs its own matrix jobs in parallel.
def test_subworkflow_jobs_run_in_parallel(
    tmp_path: pytest.TempPathFactory,
) -> None:
    from pathlib import Path

    tags: list[str] = []
    log: list[tuple[str, dict[str, Any]]] = []

    class RecordingAction:
        name = "record-provider"
        action_patterns = {}  # type: dict[str, Any]

        def run(self, action: str, parameters: dict, **kwargs: Any) -> Any:
            tags.append(parameters["tag"])
            return ("success", {}, [])

        def get_action_schema(self, action: str) -> dict:
            return {}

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

    folder = Path(str(tmp_path))
    child = folder / "child.yml"
    child.write_text(_CHILD_YAML, encoding="utf-8")
    parent = folder / "parent.yml"
    parent.write_text(_PARENT_YAML, encoding="utf-8")

    executor = WorkflowExecutor(threads=2)
    executor.action_registry._actions["record-provider"] = RecordingAction
    workflow = executor.parse_workflow(str(parent))

    results = executor.execute_workflow(
        workflow, mode="run", step_logger=logger
    )

    assert len(results) == 1
    call = results[0]["steps"]["call-child"]
    assert call["status"] == "success"
    assert call["jobs"] == 2
    assert sorted(tags) == ["asia", "cancer"]
    statuses = [status for status, _ in log]
    assert statuses[0] == "CALLING"
    assert statuses[-1] == "COMPLETED"
    assert statuses.count("RUNNING") == 2


# The run command accepts a thread count.
def test_cli_run_accepts_threads() -> None:
    runner = CliRunner()
    workflow_file = "tests/data/functional/test_cli_workflow.yml"

    result = runner.invoke(
        cli, ["run", workflow_file, "--threads", "2", "--log-depth=1"]
    )

    assert result.exit_code == 0


# A thread count below one is rejected by the command.
def test_cli_run_rejects_zero_threads() -> None:
    runner = CliRunner()
    workflow_file = "tests/data/functional/test_cli_workflow.yml"

    result = runner.invoke(cli, ["run", workflow_file, "--threads", "0"])

    assert result.exit_code != 0
    assert "0 is not in the range" in result.output


def _time_recorder(moments: list[Any]) -> Callable[..., None]:
    """Return a step logger that records when each message arrived."""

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

    return logger


def _peak_provider(
    fail_on: str | None = None,
) -> tuple[Any, dict[str, int]]:
    """Return a provider class that records its own concurrency."""
    lock = threading.Lock()
    state = {"calls": 0, "active": 0, "peak": 0}

    class PeakProvider:
        name = "peak-provider"
        action_patterns = {}  # type: dict[str, Any]

        def run(self, action: str, parameters: dict, **kwargs: Any) -> Any:
            with lock:
                state["calls"] += 1
                state["active"] += 1
                state["peak"] = max(state["peak"], state["active"])
            time.sleep(0.02)
            with lock:
                state["active"] -= 1
            if fail_on is not None and parameters.get("tag") == fail_on:
                raise ValueError(f"tag {fail_on} failed")
            return ("success", {}, [])

        def get_action_schema(self, action: str) -> dict:
            return {}

    return PeakProvider, state


# Nested sub-workflow calls share the run's action slots.
def test_nested_calls_do_not_exceed_the_action_limit(
    tmp_path: pytest.TempPathFactory,
) -> None:
    from pathlib import Path

    provider, state = _peak_provider()
    folder = Path(str(tmp_path))
    (folder / "child.yml").write_text(_NESTED_CHILD_YAML, encoding="utf-8")
    (folder / "parent.yml").write_text(_NESTED_PARENT_YAML, encoding="utf-8")

    executor = WorkflowExecutor(threads=2)
    executor.action_registry._actions["peak-provider"] = provider
    workflow = executor.parse_workflow(str(folder / "parent.yml"))

    executor.execute_workflow(workflow, mode="run")

    # Two parent jobs each run two child jobs: four actions are available
    # to run at once, but only the requested two may hold a slot.
    assert state["calls"] == 4
    assert state["peak"] == 2


# One requested thread still runs a nested workflow, just in sequence.
def test_nested_calls_complete_with_one_thread(
    tmp_path: pytest.TempPathFactory,
) -> None:
    from pathlib import Path

    provider, state = _peak_provider()
    folder = Path(str(tmp_path))
    (folder / "child.yml").write_text(_NESTED_CHILD_YAML, encoding="utf-8")
    (folder / "parent.yml").write_text(_NESTED_PARENT_YAML, encoding="utf-8")

    executor = WorkflowExecutor(threads=1)
    executor.action_registry._actions["peak-provider"] = provider
    workflow = executor.parse_workflow(str(folder / "parent.yml"))

    results = executor.execute_workflow(workflow, mode="run")

    # A low thread count slows the run down; it never fails or blocks it.
    assert len(results) == 2
    assert state["calls"] == 4
    assert state["peak"] == 1


# Three levels of workflow still share one action limit.
def test_three_levels_share_the_action_limit(
    tmp_path: pytest.TempPathFactory,
) -> None:
    from pathlib import Path

    provider, state = _peak_provider()
    folder = Path(str(tmp_path))
    for name, text in (
        ("leaf.yml", _LEAF_YAML),
        ("middle.yml", _MIDDLE_YAML),
        ("grandparent.yml", _GRANDPARENT_YAML),
    ):
        (folder / name).write_text(text, encoding="utf-8")

    executor = WorkflowExecutor(threads=2)
    executor.action_registry._actions["peak-provider"] = provider
    workflow = executor.parse_workflow(str(folder / "grandparent.yml"))

    executor.execute_workflow(workflow, mode="run")

    assert state["calls"] == 4
    assert state["peak"] <= 2


# A failing nested action is reported instead of blocking the run.
def test_failing_nested_action_is_reported(
    tmp_path: pytest.TempPathFactory,
) -> None:
    from pathlib import Path

    from causaliq_workflow.workflow import WorkflowExecutionError

    provider, _ = _peak_provider(fail_on="b")
    folder = Path(str(tmp_path))
    (folder / "child.yml").write_text(_NESTED_CHILD_YAML, encoding="utf-8")
    (folder / "parent.yml").write_text(_NESTED_PARENT_YAML, encoding="utf-8")

    executor = WorkflowExecutor(threads=2)
    executor.action_registry._actions["peak-provider"] = provider
    workflow = executor.parse_workflow(str(folder / "parent.yml"))

    with pytest.raises(WorkflowExecutionError, match="failed"):
        executor.execute_workflow(workflow, mode="run")


# A step's log lines carry the times the step started and stopped.
def test_step_log_times_reflect_when_the_step_ran() -> None:
    moments: list[Any] = []

    class SlowAction:
        name = "slow-provider"
        action_patterns = {}  # type: dict[str, Any]

        def run(self, action: str, parameters: dict, **kwargs: Any) -> Any:
            time.sleep(0.25)
            return ("success", {}, [])

        def get_action_schema(self, action: str) -> dict:
            return {}

    executor = WorkflowExecutor(threads=2)
    executor.action_registry._actions["slow-provider"] = SlowAction
    workflow: dict[str, Any] = {
        "matrix": {"dataset": ["a", "b"]},
        "steps": [
            {
                "name": "work",
                "uses": "slow-provider",
                "with": {"action": "go", "tag": "{{dataset}}"},
            }
        ],
    }

    executor.execute_workflow(
        workflow, mode="run", step_logger=_time_recorder(moments)
    )

    # Each job's two lines are released together but carry their own times.
    gaps = [
        (moments[1] - moments[0]).total_seconds(),
        (moments[3] - moments[2]).total_seconds(),
    ]
    assert all(gap >= 0.2 for gap in gaps)
