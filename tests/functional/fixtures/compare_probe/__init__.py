"""A provider that copies a file, for the compare-mode CLI tests.

Importing this package is what makes it available to a workflow as
``uses: compare_probe``, following the convention the other fixtures use.
"""

from pathlib import Path
from typing import Any

from causaliq_core import ActionInput, ActionResult, CausalIQActionProvider


class ActionProvider(CausalIQActionProvider):
    """Copy one file to another.

    The copied bytes depend only on the input, so two runs of the same
    workflow produce the same file and a compare run can prove it.
    """

    name = "compare-probe"
    version = "1.0.0"
    description = "Copies a file, so a compare run has an output to check"
    supported_actions = {"copy"}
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
        """Copy the input file to the output path."""
        source = Path(str(parameters["input"]))
        target = Path(str(parameters["output"]))
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(source.read_bytes())
        copied = {"bytes": source.stat().st_size}
        return ("success", {"parameters": {}, "result": copied}, [])
