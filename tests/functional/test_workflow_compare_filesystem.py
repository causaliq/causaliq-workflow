"""Functional tests for compare mode's isolation and verdicts.

A workflow is run once to create the baseline, then compared. The second
step reads the first step's output, so a passing comparison also proves
that a chained step reads this run's isolated copy rather than the
baseline.
"""

import shutil
from pathlib import Path
from typing import Any

from causaliq_core import ActionInput, ActionResult, CausalIQActionProvider

from causaliq_workflow.compare.report import Verdict
from causaliq_workflow.compare.session import CompareOptions
from causaliq_workflow.workflow import WorkflowExecutor

WORKFLOW = """
steps:
  - name: "copy the source"
    uses: "compare_copy"
    with:
      action: "copy"
      input: "data/source.txt"
      output: "results/copied.txt"

  - name: "copy the copy"
    uses: "compare_copy"
    with:
      action: "copy"
      input: "results/copied.txt"
      output: "results/second.txt"
"""


class _CopyAction(CausalIQActionProvider):
    """Action that copies one file to another."""

    name = "compare-copy"
    version = "1.0.0"
    description = "Copies a file, so a compare run has a chain to follow"
    supported_actions = {"copy"}
    action_patterns: dict[str, Any] = {}
    inputs = {
        "input": ActionInput(
            name="input",
            description="File to read",
            required=True,
            type_hint="str",
        ),
        "output": ActionInput(
            name="output",
            description="File to write",
            required=True,
            type_hint="str",
        ),
    }

    def _execute(
        self,
        action: str,
        parameters: dict[str, Any],
        mode: str,
        context: Any,
        logger: Any,
    ) -> ActionResult:
        """Copy the source file to the destination."""
        source = Path(str(parameters["input"]))
        target = Path(parameters["output"])
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(source.read_bytes() if source.exists() else b"")
        return ("success", {"parameters": {}, "result": {}}, [])


def _prepare(work: Path) -> Path:
    """Write the workflow and its source data, returning the workflow."""
    (work / "data").mkdir(parents=True)
    (work / "data" / "source.txt").write_bytes(b"hello")
    path = work / "compare.yml"
    path.write_text(WORKFLOW, encoding="utf-8")
    return path


def _executor() -> WorkflowExecutor:
    """Return an executor that knows the copying action."""
    executor = WorkflowExecutor()
    executor.action_registry._actions["compare_copy"] = _CopyAction
    return executor


def _baseline_run(workflow_file: Path) -> WorkflowExecutor:
    """Run the workflow once, leaving the baseline in place."""
    executor = _executor()
    workflow = executor.parse_workflow(str(workflow_file))
    executor.execute_workflow(workflow, mode="run")
    return executor


# A rerun of an unchanged workflow compares as identical.
def test_a_rerun_compares_identical(tmp_path: Path, monkeypatch: Any) -> None:
    work = tmp_path / "work"
    work.mkdir()
    workflow_file = _prepare(work)
    monkeypatch.chdir(work)
    executor = _baseline_run(workflow_file)
    workflow = executor.parse_workflow(str(workflow_file))

    executor.open_compare(CompareOptions())
    executor.execute_workflow(workflow, mode="compare")
    session = executor.compare
    assert session is not None
    verdicts = [item.verdict for item in session.comparisons]
    failed = session.failed
    temp_root = session.root
    executor.close_compare()

    assert verdicts == [Verdict.IDENTICAL, Verdict.IDENTICAL]
    assert failed is False
    assert not temp_root.exists()
    assert (work / "results" / "copied.txt").read_bytes() == b"hello"


# A changed input makes every output that depends on it different.
def test_a_changed_input_is_reported(tmp_path: Path, monkeypatch: Any) -> None:
    work = tmp_path / "work"
    work.mkdir()
    workflow_file = _prepare(work)
    monkeypatch.chdir(work)
    executor = _baseline_run(workflow_file)
    workflow = executor.parse_workflow(str(workflow_file))
    (work / "data" / "source.txt").write_bytes(b"goodbye")

    executor.open_compare(CompareOptions())
    executor.execute_workflow(workflow, mode="compare")
    session = executor.compare
    assert session is not None
    verdicts = [item.verdict for item in session.comparisons]
    failed = session.failed
    executor.close_compare()

    assert verdicts == [Verdict.DIFFERENT, Verdict.DIFFERENT]
    assert failed is True


# A compare run leaves the baseline exactly as it found it.
def test_the_baseline_is_untouched(tmp_path: Path, monkeypatch: Any) -> None:
    work = tmp_path / "work"
    work.mkdir()
    workflow_file = _prepare(work)
    monkeypatch.chdir(work)
    executor = _baseline_run(workflow_file)
    workflow = executor.parse_workflow(str(workflow_file))
    (work / "data" / "source.txt").write_bytes(b"goodbye")

    executor.open_compare(CompareOptions())
    executor.execute_workflow(workflow, mode="compare")
    executor.close_compare()

    assert (work / "results" / "copied.txt").read_bytes() == b"hello"
    assert (work / "results" / "second.txt").read_bytes() == b"hello"


# A kept compare run leaves its temporary area for inspection.
def test_keep_compare_retains_the_area(
    tmp_path: Path, monkeypatch: Any
) -> None:
    work = tmp_path / "work"
    work.mkdir()
    workflow_file = _prepare(work)
    monkeypatch.chdir(work)
    executor = _baseline_run(workflow_file)
    workflow = executor.parse_workflow(str(workflow_file))

    executor.open_compare(CompareOptions(keep=True))
    executor.execute_workflow(workflow, mode="compare")
    session = executor.compare
    assert session is not None
    temp_root = session.root
    executor.close_compare()

    assert temp_root.exists()
    shutil.rmtree(temp_root)


# A run in another mode opens no compare session.
def test_other_modes_do_not_compare(tmp_path: Path, monkeypatch: Any) -> None:
    work = tmp_path / "work"
    work.mkdir()
    workflow_file = _prepare(work)
    monkeypatch.chdir(work)
    executor = _baseline_run(workflow_file)

    assert executor.compare is None
    assert executor.close_compare() is None


# A baseline changed during the run is reported when the run closes.
def test_a_changed_baseline_is_reported(
    tmp_path: Path, monkeypatch: Any
) -> None:
    work = tmp_path / "work"
    work.mkdir()
    workflow_file = _prepare(work)
    monkeypatch.chdir(work)
    executor = _baseline_run(workflow_file)
    workflow = executor.parse_workflow(str(workflow_file))

    executor.open_compare(CompareOptions())
    executor.execute_workflow(workflow, mode="compare")
    (work / "results" / "copied.txt").write_bytes(b"tampered")

    error = executor.close_compare()

    assert error is not None
    assert "copied.txt" in error


COUNTING_WORKFLOW = """
steps:
  - name: "write a counted cache"
    uses: "compare_counter"
    with:
      action: "count"
      output: "results/counted.db"
"""


def _metrics_objects() -> list[dict[str, Any]]:
    """Return one JSON object, so the step writes a cache entry."""
    return [
        {
            "type": "metrics",
            "format": "json",
            "action": "count",
            "content": '{"entries": 1}',
        }
    ]


class _VolatileCounter(CausalIQActionProvider):
    """Write a cache entry whose volatile block changes between runs."""

    runs = 0

    name = "compare-counter"
    version = "1.0.0"
    description = "Writes a cache entry with a changing volatile value"
    supported_actions = {"count"}

    def _execute(
        self,
        action: str,
        parameters: dict[str, Any],
        mode: str,
        context: Any,
        logger: Any,
    ) -> ActionResult:
        """Return a result whose declared volatile value always changes."""
        _VolatileCounter.runs += 1
        metadata = {
            "parameters": {},
            "result": {"status": "ok"},
            "volatile": {"run_id": str(_VolatileCounter.runs)},
        }
        return ("success", metadata, _metrics_objects())


class _ResultCounter(CausalIQActionProvider):
    """Write a cache entry whose result block changes between runs."""

    runs = 0

    name = "compare-result-counter"
    version = "1.0.0"
    description = "Writes a cache entry with a changing result value"
    supported_actions = {"count"}

    def _execute(
        self,
        action: str,
        parameters: dict[str, Any],
        mode: str,
        context: Any,
        logger: Any,
    ) -> ActionResult:
        """Return a result that changes on every run without declaring it."""
        _ResultCounter.runs += 1
        metadata = {
            "parameters": {},
            "result": {"status": "ok", "run_id": str(_ResultCounter.runs)},
        }
        return ("success", metadata, _metrics_objects())


def _counter_executor(action: type) -> WorkflowExecutor:
    """Return an executor that knows a counting action."""
    executor = WorkflowExecutor()
    executor.action_registry._actions["compare_counter"] = action
    return executor


def _compare_counting(workflow_file: Path, action: type) -> list[Verdict]:
    """Run the counting workflow once, then compare it with that baseline."""
    executor = _counter_executor(action)
    workflow = executor.parse_workflow(str(workflow_file))
    executor.execute_workflow(workflow, mode="run")
    workflow = executor.parse_workflow(str(workflow_file))
    executor.open_compare(CompareOptions())
    executor.execute_workflow(workflow, mode="compare")
    session = executor.compare
    assert session is not None
    verdicts = [item.verdict for item in session.comparisons]
    executor.close_compare()
    return verdicts


def _prepare_counting(work: Path) -> Path:
    """Write the counting workflow, returning its file."""
    (work / "results").mkdir(parents=True)
    path = work / "counting.yml"
    path.write_text(COUNTING_WORKFLOW, encoding="utf-8")
    return path


# A value an action declares volatile never makes an output different.
def test_a_declared_volatile_value_compares_identical(
    tmp_path: Path, monkeypatch: Any
) -> None:
    work = tmp_path / "work"
    work.mkdir()
    workflow_file = _prepare_counting(work)
    monkeypatch.chdir(work)
    _VolatileCounter.runs = 0

    verdicts = _compare_counting(workflow_file, _VolatileCounter)

    assert verdicts == [Verdict.IDENTICAL]


# A changing value the action does not declare is still a difference.
def test_an_undeclared_changing_value_is_reported(
    tmp_path: Path, monkeypatch: Any
) -> None:
    work = tmp_path / "work"
    work.mkdir()
    workflow_file = _prepare_counting(work)
    monkeypatch.chdir(work)
    _ResultCounter.runs = 0

    verdicts = _compare_counting(workflow_file, _ResultCounter)

    assert verdicts == [Verdict.DIFFERENT]


MATRIXED_WRITER = """
matrix:
  network:
    - asia

steps:
  - name: "write a counted cache"
    uses: "compare_counter"
    with:
      action: "count"
      output: "results/counted.db"
"""

MATRIXED_READER = """
matrix:
  network:
    - asia

steps:
  - name: "read the counted cache"
    uses: "compare_reader"
    with:
      action: "count"
      input: "results/counted.db"
      output: "results/again.db"
"""


class _ReaderAction(CausalIQActionProvider):
    """Write a cache entry from a cache it reads."""

    runs = 0

    name = "compare-reader"
    version = "1.0.0"
    description = "Reads a cache and writes one, for the isolation test"
    supported_actions = {"count"}
    inputs = {
        "input": ActionInput(
            name="input",
            description="Cache to read",
            required=True,
            type_hint="str",
        ),
    }

    def _execute(
        self,
        action: str,
        parameters: dict[str, Any],
        mode: str,
        context: Any,
        logger: Any,
    ) -> ActionResult:
        """Return a result whose declared volatile value always changes."""
        _ReaderAction.runs += 1
        metadata = {
            "parameters": {},
            "result": {"status": "ok"},
            "volatile": {"run_id": str(_ReaderAction.runs)},
        }
        return ("success", metadata, _metrics_objects())


def _reader_executor() -> WorkflowExecutor:
    """Return an executor that knows the cache-reading action."""
    executor = WorkflowExecutor()
    executor.action_registry._actions["compare_reader"] = _ReaderAction
    return executor


def _snapshot(directory: Path) -> dict[str, tuple[int, int]]:
    """Return each entry's size and modification time, keyed by name."""
    return {
        item.name: (item.stat().st_size, item.stat().st_mtime_ns)
        for item in sorted(directory.iterdir())
    }


# A compare run reads its input caches without touching the baseline.
def test_a_compare_run_leaves_the_baseline_untouched(
    tmp_path: Path, monkeypatch: Any
) -> None:
    work = tmp_path / "work"
    work.mkdir()
    writer = work / "writer.yml"
    writer.write_text(MATRIXED_WRITER, encoding="utf-8")
    reader = work / "reader.yml"
    reader.write_text(MATRIXED_READER, encoding="utf-8")
    (work / "results").mkdir()
    monkeypatch.chdir(work)
    _VolatileCounter.runs = 0
    _ReaderAction.runs = 0
    executor = _counter_executor(_VolatileCounter)
    executor.execute_workflow(executor.parse_workflow(str(writer)), mode="run")
    executor = _reader_executor()
    executor.execute_workflow(executor.parse_workflow(str(reader)), mode="run")
    results = work / "results"
    before = _snapshot(results)
    before_time = results.stat().st_mtime_ns

    workflow = executor.parse_workflow(str(reader))
    executor.open_compare(CompareOptions())
    executor.execute_workflow(workflow, mode="compare")
    session = executor.compare
    assert session is not None
    verdicts = [item.verdict for item in session.comparisons]
    executor.close_compare()

    assert verdicts == [Verdict.IDENTICAL]
    assert _snapshot(results) == before
    assert results.stat().st_mtime_ns == before_time


SKIPPING_WORKFLOW = """
steps:
  - name: "skip a step whose source has no data"
    uses: "compare_skipper"
    with:
      action: "count"
      output: "results/skipped.db"
"""


class _SkippingAction(CausalIQActionProvider):
    """Report a skip, as an action does when its source holds no data."""

    name = "compare-skipper"
    version = "1.0.0"
    description = "Always reports a skip, so a compare run has no entry"
    supported_actions = {"count"}

    def _execute(
        self,
        action: str,
        parameters: dict[str, Any],
        mode: str,
        context: Any,
        logger: Any,
    ) -> ActionResult:
        """Return the status an action reports for a cell it did not run."""
        return ("skipped", {"parameters": {}, "result": {}}, [])


# A step that skipped is reported as skipped, not as a missing baseline.
def test_a_skipped_step_compares_as_skipped(
    tmp_path: Path, monkeypatch: Any
) -> None:
    work = tmp_path / "work"
    work.mkdir()
    (work / "results").mkdir()
    workflow_file = work / "skipping.yml"
    workflow_file.write_text(SKIPPING_WORKFLOW, encoding="utf-8")
    monkeypatch.chdir(work)
    executor = WorkflowExecutor()
    executor.action_registry._actions["compare_skipper"] = _SkippingAction
    executor.execute_workflow(
        executor.parse_workflow(str(workflow_file)), mode="run"
    )

    workflow = executor.parse_workflow(str(workflow_file))
    executor.open_compare(CompareOptions())
    executor.execute_workflow(workflow, mode="compare")
    session = executor.compare
    assert session is not None
    verdicts = [item.verdict for item in session.comparisons]
    refused = session.compared_nothing
    executor.close_compare()

    assert verdicts == [Verdict.SKIPPED]
    assert refused is False
