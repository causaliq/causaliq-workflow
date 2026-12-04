"""Functional tests for parallel execution with real files and caches."""

from typing import Any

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
