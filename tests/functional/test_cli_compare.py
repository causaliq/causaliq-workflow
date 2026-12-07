"""Functional tests for compare mode driven through the command line.

The provider is imported so the registry discovers it, which is the same
route a real action package takes into a `cqflow` run.
"""

from pathlib import Path
from typing import Any

import compare_probe  # noqa: F401
from click.testing import CliRunner

from causaliq_workflow.cli import cli

WORKFLOW = """
steps:
  - name: "copy the source"
    uses: "compare_probe"
    with:
      action: "copy"
      input: "data/source.txt"
      output: "results/copied.txt"
"""


def _prepare(work: Path) -> Path:
    """Write the workflow and its source data, returning the workflow."""
    (work / "data").mkdir(parents=True, exist_ok=True)
    (work / "data" / "source.txt").write_bytes(b"hello")
    path = work / "compare.yml"
    path.write_text(WORKFLOW, encoding="utf-8")
    return path


def _run(runner: CliRunner, workflow_file: Path, mode: str) -> Any:
    """Run the workflow in a mode at log depth two."""
    return runner.invoke(
        cli,
        ["run", str(workflow_file), f"--mode={mode}", "--log-depth=2"],
    )


# A rerun of an unchanged workflow exits zero and reports IDENTICAL.
def test_cli_compare_reports_identical(
    tmp_path: Path, monkeypatch: Any
) -> None:
    work = tmp_path / "work"
    work.mkdir()
    workflow_file = _prepare(work)
    monkeypatch.chdir(work)
    runner = CliRunner()

    baseline = _run(runner, workflow_file, "run")
    compared = _run(runner, workflow_file, "compare")

    assert baseline.exit_code == 0
    assert compared.exit_code == 0
    assert "IDENTICAL" in compared.output
    assert "COMPARED 1 output: 1 identical" in compared.output


# A changed input exits three and names the output that differed.
def test_cli_compare_reports_a_difference(
    tmp_path: Path, monkeypatch: Any
) -> None:
    work = tmp_path / "work"
    work.mkdir()
    workflow_file = _prepare(work)
    monkeypatch.chdir(work)
    runner = CliRunner()
    _run(runner, workflow_file, "run")
    baseline = (work / "results" / "copied.txt").read_bytes()
    (work / "data" / "source.txt").write_bytes(b"goodbye")

    compared = _run(runner, workflow_file, "compare")

    assert compared.exit_code == 3
    assert "DIFFERENT" in compared.output
    assert (work / "results" / "copied.txt").read_bytes() == baseline


# A changed baseline fails the run, whatever the outputs compare to.
def test_cli_compare_reports_a_changed_baseline(
    tmp_path: Path, monkeypatch: Any, mocker: Any
) -> None:
    work = tmp_path / "work"
    work.mkdir()
    workflow_file = _prepare(work)
    monkeypatch.chdir(work)
    runner = CliRunner()
    _run(runner, workflow_file, "run")
    mocker.patch(
        "causaliq_workflow.cli.close_session",
        return_value=(1, "baseline file changed: results/copied.txt"),
    )

    compared = _run(runner, workflow_file, "compare")

    assert compared.exit_code == 1
    assert "baseline file changed" in compared.output


# Parallel jobs are refused before the workflow runs.
def test_cli_compare_refuses_threads(tmp_path: Path, monkeypatch: Any) -> None:
    work = tmp_path / "work"
    work.mkdir()
    workflow_file = _prepare(work)
    monkeypatch.chdir(work)

    result = CliRunner().invoke(
        cli,
        ["run", str(workflow_file), "--mode=compare", "--threads=2"],
    )

    assert result.exit_code == 1
    assert "--threads=1" in result.output


# A compare run with no baseline at all is refused, not passed quietly.
def test_cli_compare_refuses_a_run_without_a_baseline(
    tmp_path: Path, monkeypatch: Any
) -> None:
    work = tmp_path / "work"
    work.mkdir()
    workflow_file = _prepare(work)
    monkeypatch.chdir(work)
    runner = CliRunner()

    compared = _run(runner, workflow_file, "compare")

    assert compared.exit_code == 1
    assert "nothing was compared" in compared.output
