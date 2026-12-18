"""Unit tests for specific action error reporting through calls."""

from pathlib import Path

from causaliq_workflow.reporting import count_results
from causaliq_workflow.workflow.subworkflow import _summarise_call


# A call summary keeps a failed child step's specific error.
def test_summarise_call_keeps_child_error(tmp_path: Path) -> None:
    results = [
        {
            "job": {"network": "asia"},
            "steps": {"learn": {"status": "error", "error": "bad data"}},
        }
    ]

    summary = _summarise_call(tmp_path / "child.yml", results, "run", {})

    assert summary["steps"][0]["error"] == "bad data"


# A call summary names the child's specific error in its error list.
def test_summarise_call_reports_child_error_detail(tmp_path: Path) -> None:
    results = [{"steps": {"learn": {"status": "error", "error": "bad data"}}}]

    summary = _summarise_call(tmp_path / "child.yml", results, "run", {})

    assert summary["errors"] == ["learn: bad data"]


# A nested call reports the leaf action's error in the final summary.
def test_nested_call_summary_reports_leaf_error(tmp_path: Path) -> None:
    child = [
        {
            "job": {"network": "asia"},
            "steps": {
                "learn": {
                    "status": "error",
                    "error": "bad data\nCalls: hc",
                }
            },
        }
    ]
    call = _summarise_call(tmp_path / "child.yml", child, "run", {})
    results = [{"job": {}, "steps": {"Call child": call}}]

    counts = count_results(results, "run")

    assert counts.errors == ["  learn [network=asia]: bad data Calls: hc"]
