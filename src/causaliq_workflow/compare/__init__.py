"""Comparison of a workflow run's outputs with an earlier run's.

The package is layered bottom-up.
:mod:`~causaliq_workflow.compare.values` compares values and metadata and
:mod:`~causaliq_workflow.compare.report` turns the result into text and
JSON; later stages add the comparators for cache objects, files and whole
runs.
"""

from causaliq_workflow.compare.files import compare_path
from causaliq_workflow.compare.metadata import (
    compare_metadata,
    declared_volatile_keys,
    unknown_result_keys,
)
from causaliq_workflow.compare.objects import compare_cache_entry
from causaliq_workflow.compare.paths import PathMap
from causaliq_workflow.compare.report import (
    MISSING,
    ComparisonResult,
    Difference,
    OutputComparison,
    Verdict,
    count_verdicts,
    format_summary_line,
)
from causaliq_workflow.compare.session import CompareError, CompareSession
from causaliq_workflow.compare.values import ValuePolicy, compare_values

__all__ = [
    "MISSING",
    "ComparisonResult",
    "CompareError",
    "CompareSession",
    "Difference",
    "OutputComparison",
    "PathMap",
    "ValuePolicy",
    "Verdict",
    "compare_cache_entry",
    "compare_metadata",
    "compare_path",
    "compare_values",
    "count_verdicts",
    "declared_volatile_keys",
    "format_summary_line",
    "unknown_result_keys",
]
