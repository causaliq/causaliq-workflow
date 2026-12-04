"""Workflow parsing and job execution entry points.

The execution mixin parses, validates and sequences a workflow's jobs.
Running one step lives in :mod:`causaliq_workflow.workflow.step_runner` and
cache writes in :mod:`causaliq_workflow.workflow.step_store`; the state they
share is declared in :mod:`causaliq_workflow.workflow.job_state`.
"""

from functools import partial
from pathlib import Path
from typing import Any, Callable, Union

from causaliq_workflow.registry import WorkflowContext
from causaliq_workflow.reporting import StepLogger
from causaliq_workflow.schema import WorkflowValidationError
from causaliq_workflow.workflow._base import WorkflowExecutorBase
from causaliq_workflow.workflow.errors import WorkflowExecutionError
from causaliq_workflow.workflow.filters import relax_step_filter_literals
from causaliq_workflow.workflow.frames import WorkflowFrame, root_frames
from causaliq_workflow.workflow.job_state import _JobState
from causaliq_workflow.workflow.matrix import _bind_parameters
from causaliq_workflow.workflow.parallel import run_tasks
from causaliq_workflow.workflow.step_log import StepLogHub


class ExecutionMixin(WorkflowExecutorBase):
    """Parsing and execution for WorkflowExecutor."""

    def parse_workflow(
        self,
        workflow_path: Union[str, Path],
        mode: str = "dry-run",
        parameters: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Parse workflow YAML file with validation.

        Args:
            workflow_path: Path to workflow YAML file
            mode: Execution mode for action validation
            parameters: Parameter names supplied by the CLI, so a workflow
                may reference them in its templates before execution

        Returns:
            Parsed and validated workflow dictionary

        Raises:
            WorkflowExecutionError: If workflow parsing or validation fails
        """
        from causaliq_workflow import workflow as _workflow_module

        try:
            workflow = relax_step_filter_literals(
                _workflow_module.load_workflow_file(workflow_path),
                parameters or (),
            )
            _workflow_module.validate_workflow(workflow)
            self._validate_template_variables(workflow, parameters or {})

            # Validate all actions exist and can run
            self._validate_workflow_actions(workflow, mode)

            self._source_path = Path(workflow_path)
            return workflow

        except WorkflowExecutionError:
            # Re-raise our own errors without wrapping
            raise
        except (WorkflowValidationError, FileNotFoundError) as e:
            raise WorkflowExecutionError(f"Workflow parsing failed: {e}")
        except Exception as e:
            raise WorkflowExecutionError(
                f"Unexpected error parsing workflow: {e}"
            ) from e

    def execute_workflow(
        self,
        workflow: dict[str, Any],
        mode: str = "dry-run",
        cli_params: dict[str, Any] | None = None,
        step_logger: StepLogger | None = None,
        validate: bool = True,
        source_path: Union[str, Path] | None = None,
    ) -> list[dict[str, Any]]:
        """Execute complete workflow with matrix expansion.

        Uses two-pass execution:

        1. Validation pass: Iterates all entries (matrix combos/cache
           entries) and validates action parameters. This catches semantic
           errors like undefined filter variables before any execution.
        2. Execution pass: If validation passes, executes the workflow.

        Caching is controlled at the step level via the 'output' parameter
        in each step's 'with' block. Each step can write to its own cache.

        Args:
            workflow: Parsed workflow dictionary
            mode: Execution mode ('dry-run', 'run', 'compare')
            cli_params: Additional parameters from CLI
            step_logger: Optional function to log step execution
                (action_method, step_name, status, matrix_values). The
                optional ``depth`` and ``detail`` keyword arguments carry
                the workflow nesting depth and a trailing detail fragment.
            validate: When True (default) run the validation pass first.
                Set False when the caller has already validated the same
                workflow to avoid a redundant pass.
            source_path: Path of the workflow file used to resolve
                relative calls to other workflows. Defaults to the last
                workflow parsed by this executor.

        Returns:
            List of job results from matrix expansion

        Raises:
            WorkflowExecutionError: If validation or execution fails
        """
        workflow, cli_params = _bind_parameters(workflow, cli_params or {})
        workflow = relax_step_filter_literals(workflow, cli_params or {})
        frames = root_frames(source_path or self._source_path)

        try:
            if validate:
                self._validate_execution(workflow, cli_params, frames)

            # Validate-only mode: skip execution pass
            if mode == "validate":
                return []

            return self._execute_jobs(
                workflow, mode, cli_params, step_logger, frames
            )

        except WorkflowExecutionError:
            # Re-raise our own errors without wrapping
            raise
        except Exception as e:
            raise WorkflowExecutionError(
                f"Workflow execution failed: {e}"
            ) from e

    def _validate_execution(
        self,
        workflow: dict[str, Any],
        cli_params: dict[str, Any],
        frames: tuple[WorkflowFrame, ...] = (),
    ) -> None:
        """Run the validation pass, raising on the first failure."""
        validation_errors = self._validate_all_entries(
            workflow, cli_params, frames
        )
        if not validation_errors:
            return
        raise WorkflowExecutionError(
            "; ".join(self._deduplicate_errors(validation_errors))
        )

    def _execute_jobs(
        self,
        workflow: dict[str, Any],
        mode: str,
        cli_params: dict[str, Any],
        step_logger: StepLogger | None,
        frames: tuple[WorkflowFrame, ...] = (),
        depth: int = 0,
    ) -> list[dict[str, Any]]:
        """Execute the workflow step by step, fanning out within a step.

        Every matrix job runs the workflow's steps in order, and the jobs
        of one step are shared between the available workers, so a whole
        step finishes across the matrix before the next step starts.
        Results keep matrix order whatever order the jobs finish in.

        Args:
            workflow: Base workflow configuration
            mode: Execution mode ('dry-run', 'run', 'force')
            cli_params: CLI parameters
            step_logger: Optional function to log step execution
            frames: Call stack leading to this workflow
            depth: Workflow nesting depth (0 for the top-level workflow)

        Returns:
            One result per matrix job, in matrix order
        """
        matrix = self._derive_workflow_matrix(workflow, cli_params)
        jobs = self.expand_matrix(matrix)
        states = [
            _make_state(
                workflow,
                job,
                _job_context(mode, matrix, job, index, len(jobs)),
                cli_params,
                step_logger,
                frames,
                depth,
            )
            for index, job in enumerate(jobs)
        ]

        for step in workflow.get("steps", []):
            threads = self._step_threads(mode, len(states))
            hub = _log_hub(step_logger, threads)
            tasks = [self._step_task(state, step, hub) for state in states]
            run_tasks(tasks, threads)

        return [_job_result(state) for state in states]

    def _step_threads(self, mode: str, job_count: int) -> int:
        """Return how many workers one step may use.

        A dry run previews every job in order so its output stays
        predictable, and a step with a single job has nothing to share.
        """
        if mode == "dry-run" or job_count <= 1:
            return 1
        return self.threads

    def _step_task(
        self, state: _JobState, step: dict[str, Any], hub: StepLogHub | None
    ) -> Callable[[], None]:
        """Return the callable that runs one step for one job."""
        if hub is None:
            return partial(self._run_step, state, step)
        return partial(self._run_grouped_step, state, step, hub)

    def _run_grouped_step(
        self, state: _JobState, step: dict[str, Any], hub: StepLogHub
    ) -> None:
        """Run one step with its log messages released as one block."""
        group = hub.group()
        previous = state.step_logger
        state.step_logger = group
        try:
            self._run_step(state, step)
        finally:
            state.step_logger = previous
            hub.flush(group)

    def _execute_job(
        self,
        workflow: dict[str, Any],
        job: dict[str, Any],
        context: WorkflowContext,
        cli_params: dict[str, Any],
        step_logger: StepLogger | None = None,
        frames: tuple[WorkflowFrame, ...] = (),
        depth: int = 0,
    ) -> dict[str, Any]:
        """Execute single job with resolved matrix variables.

        Args:
            workflow: Base workflow configuration
            job: Job with resolved matrix variables
            context: Workflow context
            cli_params: CLI parameters
            step_logger: Optional function to log step execution
            frames: Call stack leading to this workflow
            depth: Workflow nesting depth (0 for the top-level workflow)

        Returns:
            Job execution results

        """
        state = _make_state(
            workflow, job, context, cli_params, step_logger, frames, depth
        )
        for step in workflow.get("steps", []):
            self._run_step(state, step)
        return _job_result(state)

    def _run_step(self, state: _JobState, step: dict[str, Any]) -> None:
        """Execute a single step, then restore the job's matrix values.

        The step name is expanded for the current job, so a matrix value
        in the name yields a distinct name for each combination.
        """
        step_name = self._resolve_step_name(
            step, state.variables, len(state.step_results), state.step_results
        )

        if "uses" in step:
            if self._run_action_step(state, step, step_name):
                # Restore original matrix values after a completed step so
                # that dedup projection for one step does not leak into
                # the next step in the same job.
                state.context.matrix_values = state.job
        elif "run" in step:
            # TODO: Shell command execution
            raise WorkflowExecutionError(
                f"Shell command execution not yet implemented: "
                f"{step['run']}"
            )
        else:
            raise WorkflowExecutionError(
                f"Step '{step_name}' must have 'uses' or 'run'"
            )


def _job_context(
    mode: str,
    matrix: dict[str, list[Any]],
    job: dict[str, Any],
    index: int,
    total: int,
) -> WorkflowContext:
    """Return the workflow context for one matrix job."""
    return WorkflowContext(
        mode=mode,
        matrix=matrix,
        matrix_values=job,
        cache=None,
        job_index=index,
        total_jobs=total,
    )


def _make_state(
    workflow: dict[str, Any],
    job: dict[str, Any],
    context: WorkflowContext,
    cli_params: dict[str, Any],
    step_logger: StepLogger | None,
    frames: tuple[WorkflowFrame, ...],
    depth: int,
) -> _JobState:
    """Build the execution state for one matrix job."""
    return _JobState(
        workflow=workflow,
        job=job,
        context=context,
        cli_params=cli_params,
        step_logger=step_logger,
        variables={**workflow, **job, **cli_params},
        frames=frames,
        depth=depth,
    )


def _job_result(state: _JobState) -> dict[str, Any]:
    """Return the result recorded for one executed job."""
    return {
        "job": state.job,
        "steps": state.step_results,
        "context": state.context,
    }


def _log_hub(logger: StepLogger | None, threads: int) -> StepLogHub | None:
    """Return the log hub for one step fan-out, or None when serial.

    A serial fan-out writes each message as it happens, which keeps the
    real-time ``RUNNING`` line and the previous output unchanged.
    """
    if logger is None or threads <= 1:
        return None
    return StepLogHub(logger)
