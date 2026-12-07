# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).


## [Unreleased]

### Added

- **SVG charts are compared** - an `.svg` output is no longer compared as
  plain text, which reported the creation time and a per-render identifier
  as differences on every run. The comparison removes the date and the
  library version, renumbers the generated identifiers, compares the
  visible labels as text and the rest of the drawing as a digest. A PNG or
  PDF chart stays **not comparable**, because no normalisation makes it
  stable
- **Volatile metadata** - an action can return a `volatile` block holding
  values about how the execution went rather than what it produced: an
  action-measured clock, a run identifier, a resource figure. The
  framework stores it as the fifth block of the version 2 envelope, so a
  timestamp no longer has to live in `result`, and compare mode ignores
  the block. A `result` key is ignored when **either** entry's `volatile`
  block names it, so an action can move a clock out of `result` without
  invalidating a baseline captured before the move. The rule is
  symmetric, and `(unclassified field)` still marks a `result` key nobody
  has classified. `VOLATILE_KEYS` remains as the bridge until every
  action declares its own measurements
- **Compare mode** - `cqflow run --mode=compare` re-executes a workflow in
  an isolated temporary area and compares each declared output with the
  baseline an earlier `run` left behind. Cache entries are compared by
  decoding them (GraphML graphs edge by edge, with numeric tolerance),
  tables and text by value and line, and directories file by file.
  Recorded timings, the execution environment and (unless `--strict`)
  package versions are ignored. The baseline is copied before it is
  opened and its digest re-checked afterwards, so a compare run cannot
  modify it. A difference exits `3`; an output that cannot be compared
  (an image, or a trace) is reported without failing the run.
  `--baseline-root`, `--compare-dir`, `--keep-compare`, `--compare-sf`
  and `--report` control the run, and `--threads>1` is refused until the
  random stream is thread-independent
- **Parallel job execution** - `cqflow run --threads N` (or
  `CAUSALIQ_THREADS`) shares the matrix jobs of one workflow step between
  N workers, dispatched round-robin, and reports results in matrix order
  whatever order the jobs finish in
- **The thread count is the number of actions** - a run-wide action limit
  means the number you ask for is the number of actions in progress, at any
  workflow depth; a caller blocked on a sub-workflow holds no slot, so
  nesting cannot multiply the threads doing real work
- **Coherent parallel logs** - each job-step buffers its messages and
  releases them as one block when that step finishes for that job, so
  parallel jobs never interleave their output; a called workflow's block
  nests inside the call that produced it
- **Cache timings** - `cqflow describe-cache` now reports the action times
  the entries recorded: their total, mean, longest and shortest, and the
  ceiling the longest entry sets on any parallel speedup
- **`NumPy.copy_working_state()`** - `causaliq-data` can hand out an
  independent working copy over one data array, which `causaliq-discovery`
  uses so parallel structure learning jobs each sample their own copy
  while the input file is still read once per run at the maximum matrix
  sample size

### Changed

- **`split_action_metadata` returns three blocks** - the shared splitter
  now returns `(parameters, result, volatile)` so an action can declare
  its own measurements. The registry still flattens only `result` into a
  step result, so a volatile value never becomes a step output or a log
  field.
- **`causaliq-core>=0.9.0.dev2`** - the new floor carries the `volatile`
  block in the metadata envelope (`build_metadata(volatile=...)`,
  `MetadataParts.volatile`, and normalisation that keeps the block).
- **Step-major execution** - every matrix job now finishes a step before
  the next step starts, instead of one job running every step before the
  next job starts. A step that writes no cache (a plot or a summary)
  therefore sees the whole matrix's entries rather than only the first
  job's.
- **Serialised cache writes** - a step result is written through a
  connection opened under a per-file lock, so parallel jobs writing one
  cache cannot race on the token dictionary or on the reserved
  configuration entry

### Fixed

- **A baseline outside the anchor no longer escapes the compare area** -
  the copy of a baseline artefact was named by the relative path between
  the baseline and the workflow's anchor. For a baseline under a different
  tree that is a path of `..` segments, so the copy resolved outside the
  temporary root: a write outside the isolated area on every platform, and
  a `PermissionError` on macOS, which is how CI found it. Such a baseline
  is now copied under `_baseline/_external/<digest>/`. The isolated form
  of an external path also normalises back to the spelling the workflow
  used, so an absolute `output` still compares as the same file in both
  runs rather than differing by its mirror
- **A matched error is no longer reported as a failure** - an action that
  cannot process its input records an error as a cache entry, and compare
  reads that entry like any other, so a run that reproduced the baseline's
  error already had a verdict of `identical` while the step line, the
  tally and the `ERRORS:` list called the same step failed. A failed step
  whose verdict matched is now logged as `IDENTICAL (input_error)` —
  verdict first, the action's own status as a marker — counted under
  `identical` and named in the tally as
  `1467 identical (72 recording an error)`, and left out of `ERRORS:`.
  A failed step with no verdict was never compared and is still reported
  as failed, and a changed error is still a difference. The verdict also
  travels through a workflow call's step summaries, so a tally no longer
  reports matched steps as `executed`
- **A null parameter no longer differs from an absent one** - the envelope
  contract says a parameter that does not apply is absent, never `null`.
  An action that starts recording an optional parameter writes `null` where
  entries archived before it have no key, and compare reported that as a
  difference in `parameters` (the first case was `evaluate_graph`'s
  `context`). Compare now drops null parameters before comparing, at any
  depth of the block. A parameter that gains or loses a *value* is still
  reported, and `result` is untouched: a null result field is a value
  known to be empty
- **A skipped step in compare mode is no longer "no baseline"** - an action
  that reports `skipped` (its own source held no data for that cell) writes
  no entry, and compare recorded its declared output as "no baseline"
  whenever the baseline cache held no entry for that key either. So the
  step logged `SKIPPED` while the summary and the JSON report called the
  same output "without a baseline". Such an output is now reported as
  `skipped`. A skipped step whose baseline *does* hold the entry is
  reported as different, because the run has stopped producing an output
  it used to produce
- **A compare run no longer touches its baselines** - the validation pass
  now reads the isolated copy of a step's `input` cache, as every other
  reader already did. Opening a cache initialises its schema and moves it
  into write-ahead logging, so the old path created and removed SQLite's
  `-wal` and `-shm` files beside a baseline the run must leave alone
- **A compare run that compared nothing now fails** - when no output had a
  baseline the run reported every output as "no baseline" and then exited
  `0`, so a forgotten `--mode=run` looked like reproducibility. It now
  exits `1` with the reason, and the JSON report records
  `"compared_nothing": true`. A run with some baselines and some gaps is
  still not refused: a partial stage is a normal way to compare
- **Step log timestamps** - each line now carries the local time at which it
  was produced, so the `RUNNING` and `EXECUTED` lines of a parallel job show
  when the action really started and stopped, instead of both showing the
  time their block was released
- **Documentation build** - the `docs` extra pins `mkdocstrings==1.0.8` and
  `mkdocstrings-python==2.0.11` for Python 3.11 and later. `mkdocstrings`
  0.30.1 failed to render any page because `pymdown-extensions`, which
  `mkdocs-material` pulls in, now requires the Markdown instance in the
  highlighter.

## [0.6.0] Parameterised sub-workflows - 2026-12-02

### Added

- **Cache description command** - `cqflow describe-cache` reports a
  cache's file path and size, object type, possible/present/object entry
  counts and per-variable matrix coverage, plus one example entry, without
  exporting the cache
- **Predictable workflow values** - workflow YAML now uses a restricted
  scalar schema: `no`, `yes`, `on`, `off`, `01`, `0x10`, `1_000`,
  `10:30` and `2020-01-01` are text, while `true`, `false`, `null`,
  integers and decimal numbers keep their usual meaning
- **Unquoted template tokens** - a whole-value `{{name}}` token no
  longer needs quotes; tokens are protected before YAML parsing
- **Action-typed coercion** - a value quoted or written as text is
  converted to `int`, `float` or `bool` when the action declares that
  parameter type, just before the action runs
- **Bare filter literals** - `status == ok` and
  `network in [asia, cancer]` are accepted; a bare value is quoted only
  when it collides with a workflow parameter or field name
- **Version 2 metadata envelope** - cache entries now carry `provenance`,
  `parameters`, `result` and the reserved `history` block, with
  `schema_version: 2` in exported `_meta.json`
- **Execution provenance** - provider and workflow versions, the local
  action start time, monotonic elapsed seconds, and the runtime environment
  for every entry
- **Shared reporting view** - one projection of matrix values, result-object
  fields and producer metadata used by aggregation filters, `summarise` and
  `plot`
- **Qualified filter names** - metadata is addressed as
  `<action>.<field>` (for example `learn_graph.status`), with explicit
  `action.parameters.*` / `action.result.*` and provider-qualified forms
- `WorkflowCache.list_entry_summaries()` - list each entry's matrix values
  and metadata without decompressing object payloads
- **Sub-workflow completion messages** - a call step logs `COMPLETED`,
  with the cumulative step counts of the called workflow and any
  workflows it calls, when control returns to its caller; step messages
  are indented by call depth

### Changed

- **Workflow value typing** - YAML 1.1 spellings are no longer
  interpreted as booleans, octal integers, sexagesimal numbers or dates.
  A value that changed type (for example a matrix value of `010`) gets a
  new cache key; delete or regenerate obsolete caches
- **CLI `--param` values** - the CLI now follows the same rules as a
  workflow file: `--param name=no` is text, `--param id=001` keeps its
  leading zero, and dates are text
- **Matrix matching** - a number and its text spelling compare equal
  when an input cache is matched, so derived and explicit matrix values
  agree
- **Aggregation over differently-keyed caches** - a step may read input
  caches whose entries carry different dimensions when the workflow
  matrix names the dimensions they share; every key an input offers is
  available as a template variable, and a dimension the matrix does not
  name is collapsed by the grouping. A MAP step still requires its input
  caches to use the same matrix keys, which is reported once during
  validation instead of failing inside matrix derivation
- **Dependency** - requires `causaliq-core>=0.8.0.dev10` for
  `relax_filter_literals()`
- **Metadata block rename** - the action metadata block `inputs` is now
  `parameters`; explicit filter names use `action.parameters.field`
- **Provenance fields** - `started` (local ISO 8601 time with an offset and
  second precision) and `elapsed` (float seconds) replace `started_at`,
  `finished_at` and `duration_seconds`
- **Metadata standardisation** - actions may return a flat metadata mapping
  during the transition; the executor places it in `result`, records
  provenance, and constructs the envelope once
- **Export/import** - exports write `schema_version: 2`; imports normalise
  version 1 `provider -> action -> fields` metadata to the current schema
- **Aggregation scan performance** - matrix jobs now reuse a memoised
  per-cache index (matrix values and metadata only) instead of re-reading
  and fully decompressing every cache entry for every job; the index is
  invalidated when the cache is written
- **Single validation pass** - `cqflow run` now validates once: the CLI's
  execution call passes `validate=False` (the new default-`True`
  `execute_workflow` flag) so the entry-validation pass is not repeated
- **Workflow parameter defaults** - top-level scalar keys declare default
  values for step parameters; a `null` default now declares a parameter
  with no value, so it is omitted from the action when neither the caller
  nor `--param` supplies one (previously `null` meant required)
- **Parameter declaration validation** - a declared parameter must be used
  as a `{{placeholder}}` in a step, a null-default parameter may only be a
  whole-value placeholder, and an undeclared placeholder is a required
  parameter
- **`--log-depth`** - replaces `--log-level`; the integer value is the
  deepest workflow nesting level that reports messages: `0` silent, `1`
  the top-level summary (default), `2` the top-level steps, `3` also
  first-level sub-workflow steps, and so on
- **Error summary** - `ERRORS:` lines now name the matrix values that
  identify each failing combination; the list stops after ten messages
  and reports `... and N more errors`
- **Workflow engine module split** - `workflow/execution.py` is decomposed
  into `execution` (entry points and the job loop), `step_runner`,
  `step_store` and `job_state`, so every module stays within the code
  limits; public imports are unchanged
- **Single metadata splitter** - the action registry and the provenance
  layer now share `causaliq_workflow.action_metadata.split_action_metadata`
  instead of duplicating the "unwrap `result`, flat is result" rule
- Python 3.14 is now supported and tested in CI, and the default development
  interpreter is Python 3.12

### Deprecated

- Nothing yet

### Removed

- `WorkflowCache.update_entry()` - the UPDATE action pattern has been
  removed; write a complete entry with `put_typed()` instead
- `WorkflowCache.get_or_create()` - entries are written as a whole by the
  action that produced them, so there is nothing to get-or-create
- `WorkflowCache.put_from_action()` - use `put_typed()` with a
  `CacheEntry`, which is what `cache.store_action_result()` now does
- The unused `entry_type` argument of `cache.store_action_result()`
- Per-entry `updates` reporting (`entries_updated`, `would_process` and
  `_entries_would_process`/`_entries_would_skip`); a successful step now
  always counts as one new entry
- `created_at` from exported `_meta.json` files and
  `WorkflowCache.list_entries()`; the SQLite column remains internal cache
  bookkeeping for workflow and LLM caches
- `provenance.finished_at` from the metadata envelope
- Empty placeholder objects for failed runs; failures are recorded as
  metadata only
- Python 3.9 support: `requires-python` is now `>=3.10`, and the development
  environments, CI matrix and generated scripts cover Python 3.10 to 3.14

### Fixed

- **Templated aggregation inputs** - a cache-reading step whose `input`
  path holds a template such as `{{cache_dir}}/pdgs.db` now scans the
  resolved path and filter, so the matched entries reach the action
  instead of the step failing with "No cache entries matched"
- **Templated MAP matrices** - a MAP step whose `input` path holds a
  template now resolves the workflow's parameter defaults and the values
  supplied by a caller or `--param` before deriving its matrix from the
  cache. Without this, a workflow that declared no matrix ran as a single
  job, matched every entry, and failed with "this action maps one input
  entry to one output entry but matched N"; the cache's keys now expand
  into one job per entry, exactly as they do for a literal input path
- **Duplicate step names** - a repeated step name is now rejected at
  validation; step results are recorded by name, so a duplicate silently
  overwrote the earlier step's result and made the completion summary
  under-count the steps that ran
- `random()` filter resolution now accepts qualified variable names such as
  `learn_graph.seed`
- **Completion summary counts** - a called workflow's steps are now
  counted through every nesting level. A nested call was previously
  counted as an executed step, and steps below it were missed, so the
  `COMPLETED` totals reported executed steps that never ran

### Security

- Nothing yet

### Dependencies

- Requires causaliq-core >= 0.8.0

## [0.5.0] Multi-step Workflows - 2026-04-10

### Added

- **Multi-step workflow execution** - Steps execute sequentially within
  each matrix job, with step outputs available to subsequent steps via
  template variables
- **Null values as wildcards** - `null` in matrix variables treated as
  wildcards during matching; missing keys in entry metadata also match
  as wildcards, allowing caches with fewer dimensions to be consumed
  by broader matrices
- **Template variables in filter expressions** - Filter `filter`
  parameter now resolves `{{variable}}` templates before evaluation
- **`random()` function in filters** - Filter expressions support
  `random()` for random sampling of cache entries
- **Relaxed matrix matching** - Case-insensitive numeric suffix
  normalisation (k, M, G, T) and wildcard support in dimension
  matching
- **Improved CLI reporting** - Enhanced summary output for workflow
  execution results

### Dependencies

- Requires causaliq-core >= 0.7.0 (for `random()` in filter expressions)

## [0.4.0] Conservative Execution - 2026-03-26

### Added

- **Action pattern validation** - Creation (output required, matrix required,
  input prohibited), Update (input required, output prohibited, matrix
  prohibited), Aggregation (input required, output required, matrix required)
- **Update action support** - Actions that modify input cache entries by
  adding metadata sections and objects to existing entries
- **Conservative execution** - Skip work if results exist: creation skips
  if entry with matching matrix values exists in output, update skips if
  action metadata section exists in entry, aggregation skips if entry with
  matching matrix values exists in output
- `--mode=force` option to bypass conservative execution checks
- All conservative execution logic implemented in workflow executor
  (actions unaware)

### Dependencies

- Requires causaliq-core >= 0.6.0

## [0.3.0] Aggregation Workflows - 2026-03-01

### Added

- **Aggregation mode detection** - Workflow steps automatically detect
  aggregation mode when matrix is defined and step has `aggregate` parameter
  or `input` parameter pointing to `.db` cache files
- **Implicit aggregation** - Steps with `input: results.db` and a workflow
  matrix automatically aggregate entries grouped by matrix dimensions
- **Explicit aggregation** - `aggregate` parameter for explicit specification
  of input cache paths (single string or list of paths)
- **Filter expressions** - `filter` parameter accepts expressions evaluated
  against flattened entry metadata (e.g., `"algorithm == 'pc' and score > 0.5"`)
- **AggregationConfig dataclass** - Configuration model storing input caches,
  filter expression, and matrix variables
- `_is_aggregation_step()` - Detects whether step should run in aggregation
  mode based on matrix and step parameters
- `_get_aggregation_config()` - Extracts aggregation configuration from step
- `_scan_aggregation_inputs()` - Scans input caches, applies filters, and
  collects entries matching current matrix values
- `_flatten_metadata()` - Flattens nested entry metadata for filter evaluation
- `_aggregation_entries` special parameter passed to actions containing matched
  entries with full metadata and entry objects

### Changed

- Workflow executor now passes matched entries to aggregation actions via the
  `_aggregation_entries` parameter instead of raw cache paths

### Dependencies

- Requires causaliq-core >= 0.5.0 for `evaluate_filter()` function

## [0.2.0] Knowledge Workflows - 2026-02-18

### Added

- `WorkflowCache` class for storing workflow step results in SQLite databases,
  built on causaliq-core's `TokenCache` infrastructure
- `CacheEntry` model with metadata dictionary and named objects list for
  storing action outputs
- `CacheObject` model for typed objects (e.g., graphml, json) within entries
- Matrix key generation using SHA-256 hash of matrix variable values for cache
  lookups
- `MatrixSchemaError` exception for detecting matrix variable name mismatches
- `cqflow export-cache` CLI command to export cache entries to directory or zip
  file
- `cqflow import-cache` CLI command to import cache entries from directory or
  zip file
- Built-in `echo` action for testing workflow execution, cache storage, and
  export/import functionality
- `WorkflowContext.matrix_key` property for computing cache keys from matrix
  values
- Cache support for both file-based and in-memory (`:memory:`) databases

### Changed

- Action providers now inherit from `CausalIQActionProvider` (from
  causaliq-core) instead of local base class
- Action `run()` method now returns `ActionResult` tuple (status, metadata,
  objects) instead of dictionary
- Registry imports `ActionExecutionError` and `CausalIQActionProvider` from
  causaliq-core
- WorkflowCache uses `JsonCompressor` from causaliq-core for tokenised JSON
  storage
- Updated documentation to reflect causaliq-core integration

### Dependencies

- Requires causaliq-core >= 0.4.0

## [0.1.0] Workflow Foundations - 2026-02-01

### Added
- Initial project structure and scaffolding with environment setup, CLI, pytest testing and CI testing on GitHub
- Framework for plug-in actions with auto-discovery system
- YAML workflow parsing with matrix expansion and step execution
- JSON Schema validation with clear error reporting
- Template variable validation for workflow files - automatic validation of `{{variable}}` patterns against available context (workflow properties + matrix variables) with clear error messages for unknown variables
- Support for Python 3.9, 3.10, 3.11, 3.12, and 3.13
- `cqflow` short form command alias for `causaliq-workflow`
- `CausalIQAction` base class for implementing custom actions
- Comprehensive logging system with configurable log levels
- 100% test coverage
