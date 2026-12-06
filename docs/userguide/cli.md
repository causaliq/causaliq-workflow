# CLI Usage

CausalIQ Workflow provides the `cqflow` command (alias for `causaliq-workflow`)
for executing workflows and managing caches.

## Commands

| Command | Description |
|---------|-------------|
| `cqflow run` | Execute a workflow file |
| `cqflow export-cache` | Export cache to directory or zip |
| `cqflow import-cache` | Import cache from export |
| `cqflow describe-cache` | Describe a cache's entries, objects and coverage |

## Running Workflows

### Basic Execution

```bash
# Dry-run (validate and preview) - default
cqflow run workflow.yml

# Actually execute the workflow
cqflow run workflow.yml --mode=run
```

### Execution Modes

| Mode | Description |
|------|-------------|
| `dry-run` | Validate workflow and preview what would be done (default) |
| `run` | Execute workflow with conservative execution |
| `force` | Execute workflow, bypassing conservative execution |

```bash
# Preview what would happen
cqflow run workflow.yml --mode=dry-run

# Execute with conservative execution (skip completed work)
cqflow run workflow.yml --mode=run

# Force re-execution of all steps
cqflow run workflow.yml --mode=force
```

### Workflow Parameters

Supply or override workflow parameters with `--param NAME=VALUE`
(repeatable):

```bash
# Override a declared default
cqflow run workflow.yml --mode=run --param sample_size=5000

# Replace a matrix dimension with a single value
cqflow run workflow.yml --mode=run --param network=asia

# Provide a list of values for a matrix dimension
cqflow run workflow.yml --mode=run --param algorithm='[pc, ges]'
```

Values are parsed as YAML, so numbers, booleans and lists keep their
types. A name that matches a matrix dimension replaces that dimension; any
other name overrides a declared parameter or supplies a required
`{{name}}` placeholder. A value supplied for a null-default parameter
replaces the omission. Names the workflow does not use are reported as
validation errors, and repeating a name is rejected. A parameter change
does not invalidate cached entries — use `--mode=force` to re-run.

### Parallel Jobs

`--threads` sets how many matrix jobs of one step run at the same time:

```bash
# Run four structure learning jobs at once
cqflow run workflow.yml --mode=run --threads=4
```

Steps still execute in order, and every job finishes a step before the
next step starts. The jobs of a step are shared between the workers
round-robin, and the run's results are reported in matrix order whatever
order the jobs finish in.

`--threads=1` (the default) runs the jobs in sequence. Dry runs are
always sequential, so a preview reads in matrix order.

The number is the number of **actions running at once**, not the number
of threads created. A workflow that calls another runs the callee on the
calling worker, and an action slot is held only while an action itself
runs, so a run nested three deep still has exactly `--threads` actions
in progress and never more.

A low number only makes a run slower: `--threads=1` performs exactly the
same work, one action at a time, and the limit never blocks a run.

Each job's log messages are released together when that job finishes its
step, so the messages of two jobs are never interleaved; the order in
which job blocks appear is the order in which they finished. Output is
unchanged by `--threads=1`, which still reports `RUNNING` as each action
starts.

Every job writes its own cache entry, so several workers may write one
cache file. Writes are serialised per file and the actions themselves
still run in parallel. A `causaliq-discovery` structure learning step
still reads its input file once per run, at the maximum sample size the
matrix requires.

Memory grows with the number of workers, because each holds its own
sample window over the shared data. Set `CAUSALIQ_THREADS` to change the
default.

### Logging Depth

`--log-depth` sets the deepest workflow nesting level that prints
messages. Each level above the default adds one layer:

| Depth | Description |
|-------|-------------|
| `0` | No output |
| `1` | Top-level summary only |
| `2` | Adds the top-level steps and their `CALLING`/`COMPLETED` call boundaries (default) |
| `3` | Adds first-level sub-workflow steps, indented by two spaces |
| `3+` | Each further level adds the next level of sub-workflow messages |

```bash
# Show the top-level steps and the workflows they call
cqflow run workflow.yml --mode=run --log-depth=2
```

### Immediate Output

A serial run writes each message as it happens, so a long run reports
progress in real time rather than printing everything when it finishes.
When jobs run in parallel, a job-step buffers its messages and releases
them as one block the moment that step finishes for that job, so the
messages of two jobs never interleave. Each line carries the time the
message was produced rather than the time its block appeared, and a
completed step also reports its elapsed time, so a block that arrives
late still shows when its action really started and stopped.

The run also switches standard output to line buffering, so progress
printed by an action appears immediately even when the output is piped to
a file.

### Status Messages

With `--log-depth=2` or higher, each entry displays a status:

| Status | Dry-run Equivalent | Description |
|--------|-------------------|-------------|
| RUNNING | — | The action has started; printed before it runs |
| EXECUTED | WOULD EXECUTE | Entry processed successfully, with its elapsed time |
| FORCED | — | Entry processed (force mode) |
| SKIPPED | WOULD SKIP | Already completed (conservative execution) |
| IGNORED | WOULD IGNORE | Excluded by filter expression |
| FAILED | — | Action raised an exception |
| CALLING | — | A step calls another workflow |
| COMPLETED | — | A called workflow returned, with its cumulative step counts |

Example output:

```
2026-03-15 14:23:01 [./hc_std.yml] CALLING Run bnlearn hc with standard ordering
2026-03-15 14:23:01   [evaluate] RUNNING eval-step [network=asia]
2026-03-15 14:23:13   [evaluate] EXECUTED eval-step [network=asia] (12.4s)
2026-03-15 14:23:14 [./hc_std.yml] COMPLETED Run bnlearn hc with standard ordering (1 steps: 1 executed)
```

Messages from a sub-workflow are indented by two spaces per call level.
A failed run finishes with an `ERRORS:` list that names each failing step
with the matrix values that identify it, capped at ten entries followed
by `... and N more errors`.

The step name shown is the name expanded for that job, so a
`{{placeholder}}` in a step's `name` appears with its value (see
[Step Names](core_concepts.md#step-names)).

## Cache Management

### Export Cache

Export cache entries to a directory or zip file for sharing or archival:

```bash
# Export to directory
cqflow export-cache -i results/graphs.db -o ./exported

# Export to zip file
cqflow export-cache -i results/graphs.db -o results.zip
```

### Import Cache

Restore cache entries from a previous export:

```bash
# Import from directory
cqflow import-cache -i ./exported -o results/restored.db

# Import from zip file
cqflow import-cache -i results.zip -o results/restored.db
```

### Describe Cache

Inspect a cache without exporting it:

```bash
cqflow describe-cache -i results/metrics.db
```

The report shows the full path and size of the file, the object type the
cache holds, how many entries and objects it contains, and the possible
values of each matrix variable with their fill counts:

```text
Cache description

  File        : C:\work\results\metrics.db
  Size        : 1.2 MByte (1,258,291 Bytes)
  Object type : metrics
  Entries     : 8 possible / 6 with an entry / 5 with an object

Action timings (recorded):

  Total       : 42.5 min across 5 entries
  Mean        : 8.5 min
  Longest     : 21.3 min [network=sachs, sample_size=100000]
  Shortest    : 1.2 min
  Ceiling     : 2.0x with unlimited threads

Key schema (possible / entry / object):

  network (str)            8 / 6 / 5
    asia                   4 / 3 / 3
    cancer                 4 / 3 / 2

Example entry:

  key      : {"network": "asia", "seed": 1}
  object   : type=metrics, format=json, action=evaluate_graph, 2.1 KByte
  metadata : ...
```

"Possible" is the Cartesian product of the matrix values found in the
cache, because a cache does not record the matrix it was produced from.
A partitioned cache therefore shows a higher possible count than entry
count when combinations are missing. Values that were never attempted
are not known to the command.

The timings come from the `elapsed` seconds each entry records in its
provenance, so they describe the actions rather than the run. `Total` is
the work the cache holds, `Longest` is a floor that no number of threads
can go below, and `Ceiling` is their ratio: the best speedup unlimited
threads could reach, which is how much `--threads` can help. A cache
whose entries record no time omits the section.

Counting objects decompresses every entry, so a very large graph cache
takes longer to describe than an empty one.

## Workflow File Conventions

Workflow files typically use `.yml` or `.yaml` extension:

```
workflows/
├── learn_graphs.yml
├── evaluate_all.yml
└── generate_tables.yml
```

Organise related workflows in a directory structure that matches your project.

## Environment Variables

| Variable | Description |
|----------|-------------|
| `CAUSALIQ_ROOT` | Default root directory for workflows |
| `CAUSALIQ_LOG_DEPTH` | Default logging depth |
| `CAUSALIQ_THREADS` | Default number of matrix jobs to run in parallel within one step |

## Exit Codes

| Code | Description |
|------|-------------|
| 0 | Success |
| 1 | Workflow validation error |
| 2 | Workflow execution error |

## API Reference

For complete CLI details including all options and parameters, see the
[CLI API Reference](../api/cli.md).
