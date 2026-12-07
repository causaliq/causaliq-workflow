# Workflow `compare` mode

I would like to be able to ensure workflow reproducibility by adding a `compare`
option to the `--mode` parameter for the `run` workflow action. This would
create caches and output files in a temporary area and then compare
them with the original files created by an earlier run of the workflow. Differences would be reported as errors. Thus it will be possible to check that a workflow 
continues to produce the same results that it had done previously, ensuring
reproducibility of results. This may also be considered "super-integration"
testing. The challenge is that these need to work over many years even though
Python and package versions might change

Some points to note:

- cache objects (such as graphml) could be compared using the relevant core
  object type's "eq" method
- textual outputs (e.g. .tex, .md and .csv) can use standard text comparisons
- image objects may have to be .svg to ensure byte-equality over time (we may wish to extend the causaliq-analysis `plot` function to produce multiple images, 
one of which would be .svg)
- cache metadata would be part of the comparison **but** some fields which would be legitimately different should be omitted from the comparison:
  - execution timestamps and durations
  - details of the execution environment e.g. CPU., OS

Question: to what extent are/should we commit to backwards-compatability over extended times and our package development

Please develop a plan for this and highlight the issues (expected to be considerable)

---

## Status of this document

**Progress.** **Stage 1 (compare mode) is implemented and committed.** The
comparison layer is `src/causaliq_workflow/compare/` (`report`, `values`,
`metadata`, `paths`, `objects`, `files`, `session`), the command-line
helpers are `src/causaliq_workflow/cli_compare.py`, and the mode is wired
into the executor, the step runner, the step store, the reporting counts
and the CLI (`--mode=compare`, `--baseline-root`, `--compare-dir`,
`--keep-compare`, `--compare-sf`, `--strict`, `--report`, the
`--threads>1` refusal and exit code 3). Unit tests hold 100% coverage of
the package, and functional tests prove a two-step workflow compares
identical, reports a changed input as different, leaves the baseline
untouched, removes or keeps its temporary area, and that the CLI prints
`IDENTICAL`/`DIFFERENT` and exits 0 or 3. The design the code implements
is `docs/architecture/compare_mode_design.md`; the user guide documents
the mode, its options and the corrected exit-code table.

**Volatile metadata (§3A) items 1-2 are implemented.** The version 2
envelope now carries a `volatile` block (`causaliq-core` 0.9.0.dev2), an
action may return one, and compare ignores the block plus any `result` key
that **either** entry declares in it. `VOLATILE_KEYS` remains as the
bridge. §3A.8 records what each commit contains; the next workstream is
item 3, moving the fields out of `result` in `causaliq-analysis` and
`causaliq-discovery` as a `pdg-merge` compare run reports them.

**Stage 1 acceptance still outstanding.** The gate on 3.12 and 3.14, and a
`pdg-merge` slice green at `--threads=1` including the assembled assets
(images are `NOT COMPARABLE` by design, so they are judged separately).

**A chart can now be compared if it is written as SVG.** An `.svg` output
used to be compared as plain text, which reported matplotlib's creation
time and its per-render identifiers as differences on every run. Compare
now removes them, renumbers the identifiers, compares the visible labels as
text and the rest of the drawing as a digest, so two renders of one chart
match and a changed chart is reported. A PNG or PDF chart stays
`NOT COMPARABLE`. The paper's plot steps still write `.png`; switching one
to `.svg` (or teaching `plot` to write both, a `causaliq-analysis` task)
is what makes it comparable.

**A null parameter was reported as a difference.** `evaluate_graph`
records every declared parameter and writes `null` for the ones the
workflow did not supply (`evaluate_graph/request.py:_parameter_block`),
while the envelope contract says such a parameter is absent. Entries
archived before `context` existed therefore differ from every new entry by
that one key. Compare now treats a null parameter as the absent one it
stands for; the action-side tidy-up (omit null parameters) stays on the
audit list for `causaliq-analysis`.

**Two Stage 1 defects found by using the mode on `pdg-merge`, and fixed.**
A compare run in which no output had a baseline used to report every
output as "no baseline" and exit `0`, so a forgotten `--mode=run` looked
like reproducibility; it now exits `1` with the reason, and the JSON
report carries `"compared_nothing"`. And the validation pass used to scan
a step's `input` cache at its baseline path, opening it in place, which
created and removed SQLite's `-wal`/`-shm` files beside a baseline the
run must leave alone; it now reads the isolated copy, like every other
reader.

**End goal of the programme**, unchanged: results invariant with respect to
the number of threads. Compare mode is the instrument; §3A removes a
maintenance surface that would otherwise grow with every new action;
Stage 3 makes the random stream thread-independent and regenerates every
baseline; Stage 4 turns compare into the release gate at whatever
`--threads` value is in use.

Decisions 1-3 and 5-12 in §11 are settled; decision 4 (the Stage 2 pilot)
belongs to Stage 2.

Environment note: the gate's own coverage invocation works. A `pytest
--cov=<package>.<module>` run with a **dotted** module spec fails while
loading a conftest ("unable to import required dependency numpy"),
because coverage resolves a dotted spec by importing it. The gate passes
`--cov=<package>`, as `steps.py` builds it from `[tool.causaliq]`, so no
repository is affected. Measure coverage with `--cov=causaliq_workflow`
accordingly; the 100% figures above were taken that way.

This file remains the pick-up point: it records the staged plan, the
evidence gathered while planning (with file and line references, so it
need not be re-derived), the design for the next stage, and the decisions
still open.

Already in place before this task, and depended on by it: job parallelisation
(`--threads`, step-major fan-out with `ThreadPoolExecutor`), per-cache-file
write locking, and the recorded action timings surfaced by `describe-cache`.

---

# 1. Programme context: two phases

Compare mode is one instrument in a larger programme, and the *order* of work
matters more than the feature itself.

| Phase | Goal | Threads | Compare's reference |
|-------|------|---------|---------------------|
| **1** | Migrate the legacy Python paper-generation scripts (`c:\dev\causaliq\discovery\experiments\papers`) to CausalIQ workflows, adding features where needed, until results replicate | `--threads=1` is acceptable | the **legacy results** (`Trace.read(series/network, root_dir)`) |
| **2** | Retire the legacy code once replication is proven | any | the **previous workflow run** |

After Phase 2, reproducibility is simply "does this workflow reproduce itself
at whatever thread count is in use". That steady state is what compare mode
ultimately serves.

Two kinds of paper exist, and they are different jobs:

- **New, CausalIQ-native papers.** The first is `papers/pdg-merge`, built
  entirely from the new ecosystem with no legacy ancestor. Compare mode applies
  from day one; this is the immediate motivation for Stage 1.
- **Migrated papers.** These must first reproduce results produced by the
  obsolete monolithic code in `c:\dev\causaliq\discovery`. That is expected to
  be many months of work and is Stage 2.

Two clarifications that shaped the plan:

- `c:\dev\causaliq\discovery` is the **legacy** repo. It still runs, and its
  pytest suite passes periodically, but that suite exercises the *migrated*
  packages (`causaliq_core`, `causaliq_data`, `causaliq_discovery`,
  `causaliq_analysis`). "Legacy" therefore means the legacy experiment drivers
  and paper scripts, not a self-contained stack.
- Three requirements are distinct and must not be conflated:

| Requirement | Question it answers | Where the work goes |
|-------------|--------------------|---------------------|
| **Replication** | does the new code reproduce the *old* code? | migration (Stage 2) |
| **Reproducibility** | does the new code reproduce *itself*, at any thread count? | `causaliq-core` RNG (Stage 3) |
| **Equivalence** | has this output changed since the baseline? | compare mode (Stage 1) |

---

# 2. The stages, in order

Each stage states what it delivers, why it is separate, how it is finished, and
what must not be done inside it. Dependencies are strict: **0 → 1 → 2 → 3 → 4**.
Stages 1 and 2 may overlap once Stage 1 is usable.

## Stage 0 — Freeze the random stream (policy only, no code)

- **What.** `causaliq_core.utils.random` is frozen for the duration of Phase 1.
  No refactoring, no thread-safety work, no "improvements" to draw order.
- **Why.** Legacy fidelity depends on the exact draw order and on pool state
  inherited between draws (see §6.1 and §6.6). Changing it mid-migration means
  two moving targets and risks invalidating months of validation.
- **Done when.** The freeze is recorded in the module docstring and the package
  `CHANGELOG.md`, with its end condition ("until Stage 3").
- **Do not.** Add locking, per-consumer state, `set.seed` or seed derivation.

## Stage 1 — `--mode=compare` in `causaliq-workflow` (ships serial)

- **What.** The feature described in §3–§5: isolated re-execution and
  comparison of declared outputs, with statuses, a report and exit codes.
  Available for new CausalIQ-native papers immediately (`pdg-merge`).
- **Why.** It is the equivalence instrument, needed now for `pdg-merge` and
  permanently as the Phase 2 release gate.
- **Done when.** `--mode=compare` runs a slice of `pdg-merge` and reports as
  designed; unit and functional tests green at 100% coverage; documentation
  updated; `--threads>1` refused with a clear message. **Implemented and
  committed**: the synthetic two-step proof, the CLI surface and 100%
  coverage are in place. What remains is acceptance on `pdg-merge` itself
  and the green gate on 3.12 and 3.14; the volatile-metadata work (§3A) is
  what gets `pdg-merge` green.
- **Do not.** Change the RNG, add image comparison beyond "not comparable", or
  build a legacy-baseline adapter (that is Stage 2).

## Stage 2 — Legacy replication harness (analysis + research)

- **What.** A workflow run can emit traces into the legacy `series/network`
  layout under an explicit root, and the **existing** diff engine
  (`causaliq_analysis.trace.diffs`) compares them with the legacy store.
  Migrate one series at a time and fix the port until it is green.
- **Why.** It is the acceptance test for Phase 1, and it already exists — it
  must be reused, not rebuilt (see §6.3 and §6.4).
- **Done when.** One pilot series reports identical to legacy at
  `--threads=1`, and the per-series loop is documented as the migration recipe.
- **Do not.** Write a new comparator; run at `--threads>1`.

## Stage 3 — Retire legacy, then make the RNG thread-independent (atomic)

- **What.** (a) per-consumer random streams with a `contextvars` shim and
  golden-sequence plus thread-invariance tests; (b) regenerate every baseline
  against the post-fix code; (c) stand the legacy repo down as the reference.
- **Why.** Thread-independence only becomes the goal once legacy fidelity no
  longer matters. Doing it earlier buys something not yet needed and endangers
  something that is.
- **Done when.** The same stage at `--threads=1` and `--threads=N` is
  identical, and no baseline predates the change.
- **Do not.** Split this across releases: an RNG change without baseline
  regeneration leaves every baseline invalid.

## Stage 4 — Steady state

- **What.** Compare becomes the release gate at whatever thread count is used;
  the parallel guard is removed (or defaults to allowed); periodic compares run
  against archived baselines (Zenodo deposit).
- **Done when.** `pdg-merge` `run-all.yml` compares green at `--threads=4`.

---

# 3. Stage 1 design — compare mode

## 3.1 What "compare" means

`cqflow run <workflow>.yml --mode=compare`:

1. Re-executes every action of the workflow (no skipping, no reuse), writing
   all caches and files into an isolated temporary area.
2. Compares each declared output — the `output` value of each step — against the
   baseline written by an earlier `run`.
3. Reports differences per output with field-level detail and exits non-zero
   when the run is not reproducible.
4. **Never modifies the baseline**, not one byte and not one timestamp.

Declared output is the boundary: anything an action writes that is not its
`output` parameter is handled by isolation (§3.2) but is not compared, because
the executor does not know it exists.

## 3.2 Isolation: temporary area and path map

The hard problem: in a chained workflow, step 2 reads a cache that step 1 wrote.
If step 1 writes to temp and step 2 reads the baseline, the chain mixes new and
old data and compares nonsense.

- A `CompareSession` (owned by the executor, one per run, shared by called
  workflows) keeps a bidirectional path map: each resolved `output` is
  registered (`results/x.db` → `<temp>/results/x.db`) *before* the action runs,
  and every resolved `input` (string or list), `reference` and `trace` is
  translated through it before the action runs.
- Untranslated paths keep their original meaning, which is exactly right for
  genuinely external inputs (datasets, reference networks, exogenous caches).
- Paths are canonicalised (`abspath` + `normcase`) so `../results/x.db` and
  `results/x.db` hit the same entry.
- Temp root: `tempfile.mkdtemp(prefix="cqflow-compare-")` by default,
  mirroring CWD-relative structure; `--compare-dir` to choose, `--keep-compare`
  to retain. Paths escaping the anchor map to `<temp>/_external/<hash>/<name>`.
- **Side files.** Actions may derive paths from `input`/`output` (a plot writing
  a sibling image, `migrate_trace` writing `metadata.json`). To stop those
  reaching the baseline, compare mode changes the process CWD into the temp root
  for the duration of the run, with baseline reads passed as absolute paths.
  Limitation to document: a relative path parameter outside
  `input`/`output`/`reference`/`trace` is not translated.
- **Baseline protection**, two independent guards:
  - baseline caches are **copied** to `<temp>/_baseline/` before being read
    (`*.db`, `*.db-wal`, `*.db-shm`), because opening a `WorkflowCache` creates
    schema and switches to WAL, i.e. it writes;
  - `sha256` over each compared baseline file before and after the run; any
    change aborts with a hard error naming the file.

## 3.3 Exogenous inputs

An output whose path is not written earlier in the same compare run is
**exogenous**: it is read from the baseline and never recomputed, and it is
reported as `EXOGENOUS`.

This is not an optimisation, it is what makes `pdg-merge` checkable at all.
Stage `03_fusion` consumes `01_bnsl/bnsl-pdgs.db` and `02_llm/llm-pdgs.db`;
the second is LLM output, which is neither cheap nor reproducible. Comparing
stage by stage, with earlier stages' caches as exogenous inputs, is both the
cheap and the meaningful unit of work.

## 3.4 Comparison contract per kind

A comparator registry keyed by format (files) and object type (cache objects),
falling back to bytes with an explicit `BYTES` verdict. Never a silent pass on
an unknown kind.

| Kind | Comparison | Notes |
|------|-----------|-------|
| cache entry, `dag`/`pdg` graphml | decode to core objects, `__eq__` fast path, then a structural diff (node set, edge dict) with `values_same` tolerance | `PDG.__eq__` is exact on probabilities, so tolerance lives in the fallback and the report shows the maximum deviation |
| cache entry, `metrics`/`json` | parse JSON, recursive mapping compare with tolerance and diff paths (`result.f1`) | gives the `5 edge changes`-style detail the old logging design sketched |
| cache entry, trace | delegate to `causaliq_analysis.trace.diffs` (`compare_entry`, `nums_diff`, `diffs_summary`) | reuse, not reinvention; the same engine serves Stage 2 |
| cache entry, failure (no object) | `result.status` and `result.error` exactly | a failure is a result |
| `.csv` | stdlib `csv`; header/row/column sets exact, numeric cells with tolerance | stdlib, not pandas, so the comparator cannot drift with the parser |
| `.tex` `.md` | canonicalise EOL and trailing whitespace, then exact text | tables render at fixed precision, so this is naturally portable |
| directory output | recursive walk, file set exact, per-file rules above | `output` may name a directory |
| `.svg` | normalise matplotlib metadata and ids, then text | behind a flag until proven on our matplotlib version |
| `.png` `.jpg` `.pdf` | presence, size, dimensions; verdict `NOT COMPARABLE` | they embed dates and library versions; say so rather than pretend |

## 3.5 Metadata comparison and the volatility policy

> **Superseded for the going-forward policy by §3A.** What is written below
> is what shipped in Stage 1: the name-based allowlist in
> `compare/metadata.py` plus the `(unclassified field)` note. §3A replaces
> it with a declared `volatile` block. Keep this section as the record of
> the bridge, and of why it was not sustainable.

Compare `parameters` and `result` recursively. Ignore, by explicit rule (never
by heuristic):

- `provenance.started`, `provenance.elapsed`, `provenance.environment` — the
  original request's list;
- SQLite row bookkeeping (`created`/`updated`), never surfaced because compare
  reads through `WorkflowCache` and never raw bytes;
- token ids and compressed blobs, for the same reason: decoded values only.

Two further categories the request did not list, which must be decided rather
than discovered:

- **`provenance.provider_version` and `workflow_version`.** Over years these
  always differ. Informational in the default `portable` profile; compared in
  `strict`. Otherwise every package upgrade fails the check, which would defeat
  the purpose.
- **Timing-like keys inside `result`.** The cache type model records
  "action-measured timings and counts" there. Enumerate the keys actually
  written by `causaliq-discovery` and `causaliq-analysis`, classify each as data
  or timing, and add a **census test**: a version-2 metadata key that no
  classification rule covers fails the build. That converts "we forgot to ignore
  a timestamp" from a silent multi-year false alarm into a test failure today.

## 3.6 Statuses, report and exit codes

Aligned with the design already written in
`docs/architecture/logging_architecture_design.md:100-114` and the unused
`TaskStatus.IDENTICAL` / `DIFFERENT` in `status.py:37-42`:

```text
2026-12-06 10:12:44   [evaluate] IDENTICAL bnsl-check [network=asia] (1.9s)
2026-12-06 10:13:02   [evaluate] DIFFERENT bnsl-check [network=child] (2.1s)
  result.shd: baseline 12, new 13
2026-12-06 10:44:11 [causaliq-workflow] COMPARED 6 outputs: 5 identical,
  1 not comparable
```

- `StepCounts` (`reporting.py:55-79`) gains `identical`, `different`,
  `not_comparable`, `no_baseline`, `exogenous`; `format_summary`
  (`reporting.py:125-136`) words a compare summary. Dry-run wording is unchanged.
- `_completion_status` (`workflow/step_store.py:134-141`) returns
  `IDENTICAL`/`DIFFERENT` in compare mode; failures stay `FAILED`.
- Per-job comparison happens inside the job-step, so `--threads` parallelises
  it; a **post-step coverage pass** (`workflow/execution.py:199-205`) compares
  key sets across the whole output — new and missing entries — which cannot be
  per job.
- Detail is capped by the existing `limit_errors` (ten lines plus
  `... and N more`).
- `--report PATH` writes machine-readable JSON (per-output verdict, difference
  count, first N differences, input file hashes) for CI.
- Exit codes: `0` identical, **`3` differences found**, `1` validation error,
  `2` execution error. This also settles an existing defect: the docs table
  (`docs/userguide/cli.md:282-288`) claims `2` for execution while the code
  exits `1` (`cli.py:187-260`). Correct the table in the same pass.

## 3.7 CLI surface

- `--mode` choice gains `compare` (`cli.py:110-116`).
- `--compare-dir DIR`, `--keep-compare`, `--baseline-root DIR`,
  `--compare-sf N` (significant figures, default 10), `--strict`,
  `--strict-versions`, `--reuse GLOB`, `--report PATH`.
- `--threads>1` is refused in compare mode until Stage 3, with a message naming
  the reason and the report recording the thread count. Refusal rather than a
  silent downgrade, because "what you tested is what you run" is the property at
  stake.

## 3.8 New modules and wiring points

New package `src/causaliq_workflow/compare/`, each module inside the ~200
executable-statement limit with 5–15 statement functions and nesting ≤ 2
(`docs/development_policy/01-code.md`):

| File | Responsibility | ~statements |
|------|----------------|-------------|
| `compare/__init__.py` | re-export `CompareSession`, `compare_outputs`, `Difference` | 10 |
| `compare/session.py` | temp root, path map, redirect/translate, baseline copy, hash guard | 150 |
| `compare/values.py` | recursive value and metadata comparison, volatility policy, diff paths | 150 |
| `compare/objects.py` | cache object comparison (graph decode, JSON, trace delegation, failures) | 160 |
| `compare/files.py` | file and directory comparison by suffix | 130 |
| `compare/report.py` | `Difference`, `OutputComparison`, formatting, JSON report, verdict | 140 |

Wiring is additive only — no moves, no renames (Hat 1):

| File | Change | Anchor |
|------|--------|--------|
| `workflow/executor.py` | hold the session, created lazily for `mode == "compare"` | `__init__` |
| `workflow/step_runner.py` | register `output`, translate `input`/`reference`/`trace`; add `"compare"` to the caching-mode gate | `:172-198`, `:232-235` |
| `workflow/execution.py` | open/close the session around `_execute_jobs`; post-step coverage pass | `:199-205` |
| `workflow/step_store.py` | compare the fresh entry with the baseline entry, attach the verdict | `:134-141` |
| `reporting.py`, `cli_report.py` | compare counts and summary wording | `:55-79`, `:125-136` |
| `cli.py` | `compare` in `--mode`; the new options; exit code 3 | `:110-116` |
| `workflow/_base.py` | declare the new mixin surface | — |
| `schemas/causaliq-workflow.json` | unchanged: no new workflow keys | — |

Note `schema.py:15`: top-level workflow keys are parameter defaults (scalars or
lists), so there is no place for a workflow-level `compare:` configuration
block. Per-workflow policy would need a schema change; CLI options are the
route for now.

## 3.9 Tests for Stage 1

- `tests/unit/compare/test_values.py` — tolerance, NaN and zero handling, nested
  diff paths, missing and extra keys, the volatility rule table.
- `tests/unit/compare/test_metadata.py` — the census test plus "every volatile
  key is ignored at any depth".
- `tests/unit/compare/test_objects.py` — identical graphs, one edge changed,
  probability drift, metrics JSON, failure entries, trace delegation.
- `tests/unit/compare/test_files.py` — CSV tolerance, `.tex`/`.md` EOL
  canonicalisation, SVG normalisation, binary `NOT COMPARABLE`, directories.
- `tests/unit/compare/test_session.py` — map determinism, escaped paths,
  concurrent registration, baseline copy and tamper detection.
- `tests/functional/test_workflow_compare_filesystem.py` — a two-step workflow
  (cache, then a MAP step reading it) run, then compared: identical; then
  perturb a result → `DIFFERENT`, exit 3; assert baseline hashes unchanged and
  the temp area is cleaned or kept as asked. Reuse
  `tests/functional/fixtures/test_action`.
- `tests/functional/test_cli_compare.py` — flags, exit codes 0/3, JSON report
  shape.
- 100% coverage is required by the gate; the comparators are pure functions, so
  this is achievable without contortion.

## 3.10 Documentation for Stage 1

New `docs/architecture/compare_mode_design.md`; update
`docs/userguide/cli.md` (modes table, exit codes, options),
`docs/userguide/caching.md` (baseline lifecycle and archiving),
`docs/api/cli.md`, `docs/architecture/overview.md:97` (it already advertises
`--mode=compare`), `docs/architecture/logging_architecture_design.md`
(reconcile the compare statuses with what ships), `mkdocs.yml`, `CHANGELOG.md`,
and `docs/roadmap.md`.

---

# 3A. Volatile metadata — agreed plan (items 1-2 implemented)

## 3A.1 What prompted it

The first real use of compare mode, on
`papers/pdg-merge/workflows/01_bnsl/03_create-bnsl-pdgs-hailfinder.yml`,
reported **12 differences out of 12**, every one of them
`result.timestamp: baseline '2026-11-18T…', new '2026-12-08T…'`. The field
is a genuine timestamp, written by `causaliq-analysis` in four places
(`best_graph.py:441`, `merge_graphs.py:620`, `execution.py:202/307/416`),
and the volatility policy had not classified it, so compare reported it as
a difference.

Three defects were found and fixed in the same pass, and committed with
Stage 1:

1. **A baseline copy did not normalise to the workflow's own path.**
   `PathMap.normalise` stripped the temporary root but not the
   `_baseline` directory, so an *exogenous* input recorded
   `_baseline/papers/…/bnsl.db` while the baseline recorded
   `papers/…/bnsl.db`. Every step that reads an existing cache therefore
   differed. Fixed with `_without_baseline` and a shared
   `paths.BASELINE_DIR`.
2. **`timestamp` added to `VOLATILE_KEYS`.**
3. **The per-output detail block was never printed.** The differences were
   already in the JSON report; `cli_compare.summarise` now appends
   `OutputComparison.detail_lines`, so the log names the field. Without
   this, every future surprise is a puzzle instead of a message.

Items 1 and 2 fixed the symptom. This section addresses the cause.

## 3A.2 The version-2 envelope today

`causaliq_core.metadata` defines four reserved blocks
(`RESERVED_KEYS = {"provenance", "parameters", "result", "history"}`,
`SCHEMA_VERSION = 2`):

```text
{
  "provenance": { provider, provider_version, workflow_version, action,
                  started, elapsed, environment },   ← framework writes it
  "parameters": { … effective action parameters … },  ← action writes it
  "result":     { … what the action produced … },     ← action writes it
  "history":    { … inherited from earlier actions … }
}
```

`PROVENANCE_KEYS` is that fixed seven-name tuple; `build_metadata()`
assembles the envelope, `_build_provenance()` fills every key, and
`_normalise_v2()` **rebuilds** `provenance` from `PROVENANCE_KEYS`, so an
obsolete provenance field is dropped rather than carried forward.
`causaliq-workflow` collects the clocks and environment itself
(`workflow/provenance.py`), so an action cannot write provenance even if
it wants to.

Compare's treatment of each block:

| Block | Compare |
|---|---|
| `provenance` | ignores `started`, `elapsed`, `environment`; compares `provider` and `action`; versions only under `--strict` |
| `parameters` | compares, after normalising recorded paths |
| `result` | compares, minus `VOLATILE_KEYS`, with `(unclassified field)` on any name no rule covers |
| `history` | compares — always `{}` today because no caller passes it |

The point of §3A: **run-dependent values already have a home**
(`provenance`), but only the framework can write there, so an action that
measures its own execution has nowhere to put it and reaches for `result`.

## 3A.3 Why the allowlist is a bridge, not a policy

`compare/metadata.py` classifies every field name into `DATA_KEYS`,
`VOLATILE_KEYS` or `VERSION_KEYS`; a name in none of them is
*unclassified*, is still compared, and carries the note
`unclassified field`. That is safe (never a silent pass) but not
sustainable: the knowledge — "this field is a measurement of the
execution, not a property of the result" — belongs to the action package
that writes it, in another repository. Every new field would need a
coordinated edit here, and until it lands that paper's compare is red.

## 3A.4 The agreed design: a `volatile` block

An additive fifth reserved block, and one new comparison rule.

```text
{
  "provenance": { … },        framework: identity, clocks, environment
  "parameters": { … },        compared (paths normalised)
  "result":     { … },        compared — a clock does not belong here
  "volatile":   { … },        ignored entirely: values about how the
                              execution went, never a property of the result
  "history":    { … }
}
```

Change list:

| Where | Change |
|---|---|
| `causaliq-core/metadata.py` | `RESERVED_KEYS` += `"volatile"`; `build_metadata(volatile=…)`; `_normalise_v2` adds `"volatile": dict(metadata.get("volatile") or {})`; `MetadataParts` gains the field (default `{}`); `split_metadata` returns it |
| `causaliq-workflow/action_metadata.py` | `split_action_metadata` splits three ways, so an action can return `volatile` |
| `causaliq-workflow/compare/metadata.py` | ignore the `volatile` block wholesale; apply the self-describing rule below |
| `causaliq-analysis`, `causaliq-discovery` | move each volatile field out of `result` and into `volatile`, as discovered |

**No schema version bump.** An added optional block normalises to `{}` for
entries written before it, so readers stay compatible in both directions.

### The self-describing rule

> A key inside `result` is ignored when **either** entry's `volatile`
> block names it.

This is what makes the migration possible without regenerating the
baseline and without any central list. An archived entry holds
`result.timestamp` and has no `volatile` block; the entry this run writes
holds `volatile.timestamp` and no `result.timestamp`. Under the rule the
baseline's key is suppressed because the *new* entry declares it, so the
move is invisible to the comparison.

Two properties to record:

- the rule is symmetric, so argument order cannot matter;
- the residual risk is explicit and inspectable: an action could silence a
  genuine data field by naming it in `volatile`. That is an authoring
  decision made in the open, in the same entry as the value, which is
  where such a decision belongs.

## 3A.5 The operating model: discovery by running

Enumerating fields up front is not required. The loop is:

1. `cqflow run <workflow>.yml --mode=compare` and read the report; every
   difference names its field, and an unclassified field says so.
2. If the field measures the execution: move it from `result` into the
   action's `volatile` block.
3. If it is data: leave it; the difference is real and must be explained.
4. Re-run. Repeat until the workflow is green.

This is accepted deliberately for new work: the run is the discovery tool,
the report names the item, and the fix is one edit in the action rather
than a line in a table in another repository.

## 3A.6 When the exception list goes

`VOLATILE_KEYS` can be **deleted as soon as every action is migrated** — no
cache regeneration is needed, because compare mode always writes the new
entry with current code, so one side of every comparison carries the
declaration and pre-migration comparisons never happen. The legacy entries
exist only for entries whose action has not yet been migrated.

Pre-flight before deleting it: confirm `history` is still always `{}`
(`build_step_metadata` does not pass it), because a volatile field
inherited through `history` would otherwise start comparing.

## 3A.7 Regeneration, and the evidence to keep

Once every action is migrated the caches can be regenerated so their
metadata sits in the right blocks. That is tidy, not required for
correctness — and it is the **only irreversible step** in this plan:

1. move the old archive aside (or to the deposit); do not overwrite it in
   place;
2. capture the green compare run (`--report`) and the baseline digests —
   that report is the record that the new code reproduced the old numbers;
3. regenerate;
4. verify once more by comparing the regenerated caches against the
   **kept** old archive with `--baseline-root <old archive>`. This second
   pass only works because the new entries declare their volatile keys,
   which is what lets the regeneration be verified rather than hoped for.

Stage 3 regenerates every baseline anyway for the RNG change, so the two
regenerations may be folded into one if the metadata migration can wait;
otherwise pay twice. Stage 0 still stands: do not touch the RNG before
that regeneration.

## 3A.8 Work split

| # | Work | Repository | Exit condition |
|---|---|---|---|
| 1 | `volatile` block in the envelope + `split_action_metadata` | `causaliq-core`, `causaliq-workflow` | block carried, default `{}`, tests green |
| 2 | Compare ignores `volatile`, and applies the self-describing rule | this repo | tests, 100% coverage |
| 3 | Move fields as discovery reports them | `causaliq-analysis`, `-discovery` | no clock or measurement inside a `result` dict |
| 4 | `pdg-merge` green, including the assembled assets | research | compare exits 0; `NOT COMPARABLE` images judged separately |
| 5 | Delete `VOLATILE_KEYS` and its rules | this repo | legacy entries gone |
| 6 | Archive evidence, regenerate, re-verify | research | old archive kept; second compare green |

Items 1 and 2 are done: `causaliq-core` 0.9.0.dev2 carries the block and
`causaliq-workflow` 0.7.0.dev5 splits, stores and compares it. Item 3 has
not started.

## 3A.9 Deliberately not done

- **No heuristic value sniffing** (for example "ignore ISO-8601 strings").
  Volatility is a declared property, never guessed from a value.
- **No `UNCLASSIFIED` verdict.** *Settled:* a difference on a field nobody
  has classified **fails the run**, because that failure is the discovery
  signal this plan relies on. The `(unclassified field)` note stays as the
  diagnostic.
- **No census corpus for now.** It was designed to move discovery from a
  paper run into the action package's build; it remains a good idea but
  needs a captured corpus per producer, so it is deferred to §10.
  Discovery by running is accepted instead.
- **No per-workflow volatility configuration**; it would need a schema
  change, and `schema.py` has no place for it.
- **No schema version bump**; the block is additive.

## 3A.10 Decisions recorded

1. **Block name `volatile`.** Rejected: `timings` (true today, wrong the
   moment a resource figure such as memory usage appears), `measurements`
   (wrong for a hostname or a run id), `execution` and `action_provenance`
   (read as duplicating `provenance`). `volatile` is a contract word — "this
   varies between runs without the result changing" — which stays true
   whatever the contents become. Its precision comes from one documented
   sentence, not from the noun.
2. **Discovery by running** is the accepted operating model for new work.
3. **An unclassified field fails the run** (no third verdict).
4. **The exception list is a bridge**, deleted when every action is
   migrated, independent of cache regeneration.
5. **The self-describing rule** replaces any temporary per-field entry: the
   entry declares its own volatile keys.
6. **Evidence retention** before regeneration: old archive kept aside, green
   report captured, second verification with `--baseline-root`.

---

# 4. Stage 2 detail — legacy replication harness

## 4.1 The machinery already exists

- Legacy driver: `discovery/experiments/run_learn.py` already supports
  `action: skip / compare / strict / replace` (`:41-45`), reading previous
  results with `existing = Trace.read(series + '/' + network, root_dir)`
  (`:253`) and writing with `trace.save(root_dir)` (`:202`).
- Legacy baseline format: a per-series/per-network store of traces, keyed by
  `N{N}_{sample_num}`, under a root directory (`data.EXPTS_DIR` by default).
- The **new** repo carries the same engine: `causaliq_analysis.trace.trace`
  with `read` (`:144`), `save` (`:339`), `diffs_from` (`:474`) and `__eq__`
  (`:580`), and `causaliq_analysis.trace.diffs` with `nums_diff`,
  `compare_entry`, `_arcs_and_activity_differ`, `_score_differs`,
  `_knowledge_diff`, `_blocked_diff`, `update_diffs` and `diffs_summary`.

So the semantic comparison of learning results — arcs, scores, activity,
blocked entries, knowledge decisions, with numeric tolerance — is **already
written and already ported**. Stage 2 must not reinvent it.

## 4.2 What still has to be built

1. A way for a workflow run to write its traces into the legacy
   `series/network` layout under an explicit root (`--trace-root`), so the two
   sides are comparable. This is plumbing, not a new engine.
2. A thin comparison entry point: read the legacy trace and the new trace and
   call `diffs_from` / `diffs_summary`, printing the summary. A standalone
   script in `causaliq-research` is the right first form; promote it to a CLI
   subcommand only if it proves durable.
3. The per-series loop, documented as the migration recipe.

## 4.3 The loop

1. Choose a pilot series (one series of one paper — see open decision 4).
2. Run the legacy script for that series to capture the baseline trace store.
3. Run the equivalent workflow at `--threads=1` with `--trace-root` pointing at
   a fresh directory.
4. Diff the two with the existing engine; read the summary.
5. Fix the port (or the workflow feature it is missing) and repeat until
   identical.
6. Record the series as replicated, then take the next one.

Only after this loop is green for a paper is it safe to stop depending on the
legacy script for it. Retiring the legacy repo altogether is Stage 3.

---

# 5. Stage 3 detail — RNG thread-independence, then baseline regeneration

## 5.1 The change (in `causaliq-core`)

1. `StableRandomStream` — a private copy of the 1024-number constant with its
   own cursor and rotation state, replacing the module-level `_stable_random`,
   `_stable_random_offset` and `_rng`.
2. `RandomIntegers` holds one internally; its public API and, for an isolated
   consumer, its values are unchanged — today's `__iter__` reset is what makes
   that true.
3. `stable_random()` and `init_stable_random()` become `contextvars`-backed so
   the legacy-style direct callers in `causaliq-discovery` keep working and
   become concurrency-safe.
4. `random_generator()` becomes per context, or is retired from action code.
5. Optionally, generated R scripts gain `set.seed()`; not needed for
   `pdg-merge` but needed for any stochastic R algorithm.

## 5.2 Tests that must exist

- **Golden sequence**: values captured before the change must still match,
  proving the migration is behaviour-preserving for isolated consumers.
- **Thread invariance**: N threads × M draws must equal the single-threaded
  reference. This is the test whose absence allowed the parallel fan-out to ship
  a silent correctness bug, so it is not optional.

## 5.3 The quirks must be decided, not discovered

Four places where today's behaviour is accidental rather than designed (see
§6.6). Each must either be preserved deliberately or dropped deliberately, with
the decision recorded:

- the non-resetting knowledge draw path when `expertise == 1.0` with
  `partial: true`;
- reliance on pool state inherited across experiments;
- `ordered_nodes()` tie-breaking;
- the names-plus-deterministic-order interaction.

## 5.4 Baselines regenerate atomically

Every archived baseline is invalid after this change. Regenerate them in the
same step, then remove `--threads>1` as a compare-mode restriction (Stage 4).
Splitting the RNG change from the baseline regeneration leaves a window in which
nothing can be verified.

---

# 6. Evidence gathered while planning

Everything here was verified by reading the code; it is recorded so a new
session does not have to re-derive it. Line numbers are as at the planning date
and may drift.

## 6.1 The random stream is one process-global, mutating pool

`causaliq-core/src/causaliq_core/utils/random.py`:

- `:1027-1031` three module globals: `_rng = default_rng(1)`,
  `_stable_random: list[float] | None`, `_stable_random_offset: int`.
- `:1100-1133` `stable_random()` **pops** a value out of the shared pool and then
  **rotates** the pool:
  `pop_idx = _stable_random_offset % len(_stable_random)`,
  `rando = _stable_random.pop(pop_idx)`,
  `shift = round(rando * len(_stable_random)) + _stable_random_offset`.
- `:1136-1148` `init_stable_random(offset)` resets offset and clears the pool.
- `:1192` `RandomIntegers.__iter__` calls `init_stable_random(self._subsample)`.
- No lock, no thread-local, no per-consumer state anywhere in the module.

Consequences:

- The *n*-th draw of any consumer depends on **every** draw made by anyone since
  the last reset.
- Each randomising consumer resets before drawing, so an **isolated** consumer
  is deterministic. That is why sequential legacy runs reproduced, and why
  `--threads=1` replication is plausible.
- Two concurrent consumers interleave resets and pops on one pool: each gets a
  corrupted sequence, and which values it gets depends on thread timing. Any
  workflow using order/name/knowledge randomisation, or `random()` in a filter,
  therefore produces **different results at different `--threads` values**.
  This is a correctness defect in the parallel feature, not only a compare-mode
  concern.

## 6.2 Who draws, and from where

| Call site | Draws for |
|-----------|-----------|
| `causaliq-discovery/src/causaliq_discovery/input.py:394,399` → `causaliq-data/src/causaliq_data/data.py:101,126` | variable order and variable names, per job seed |
| `causaliq-discovery/src/causaliq_discovery/learn/knowledge.py:104,211,230,245` | the human simulator |
| `causaliq-discovery/src/causaliq_discovery/learn/knowledge_params.py:233,244,247,317,382` | knowledge parameters |
| `causaliq-core/src/causaliq_core/utils/filter_expr.py:89` | `random(count, seed)` in filters |
| `causaliq-core/src/causaliq_core/cpt.py:199`, `lingauss.py:143` | shared numpy `Generator` via `random_generator()` |

Already safe (local, seeded): `causaliq-data/src/causaliq_data/pandas.py:396`
(`sample(..., random_state=seed)`) and `numpy.py:261` (local `default_rng(seed)`).
So row sampling is fine; the unstable part is ordering/name/knowledge
randomisation and filter random selection.

## 6.3 The trace diff engine already exists

- `causaliq-analysis/src/causaliq_analysis/trace/trace.py`: `read` (`:144`),
  `save(root_dir)` (`:339`), `diffs_from` (`:474`), `__eq__` (`:580`).
- `causaliq-analysis/src/causaliq_analysis/trace/diffs.py`: `DiffType` (`:26`),
  `nums_diff` (`:36`, tolerance-aware), `blocked_same` (`:76`),
  `compare_entry` (`:132`), `_arcs_and_activity_differ` (`:164`),
  `_score_differs` (`:174`), `_other_numeric_diff` (`:191`),
  `_blocked_diff` (`:209`), `_knowledge_diff` (`:226`), `_act_cache_diff`
  (`:240`), `update_diffs` (`:257`), `diffs_summary` (`:350`).

This is the semantic comparator Stage 1 should delegate trace comparison to and
Stage 2 should use as its replication oracle.

## 6.4 The legacy driver and its baseline format

`c:\dev\causaliq\discovery\experiments\run_learn.py` (legacy, still runnable):

- `:41-45` `action` is `skip`, `check`/`compare`, `strict` or `replace`.
- `:79-84` rows are set first: `seed = sample_num if (ROWS or SAMPLE in
  randomise) and datagen != 'none' else None`, then `data.set_N(N, seed,
  random_selection)`.
- `:100-110` names second; order last, with `Ordering.OPTIMAL/WORST` taking
  precedence over `Randomise.ORDER`; `order = bn.dag.ordered_nodes()`, reversed
  for WORST.
- `:202` `trace.save(root_dir)`; `:253` `existing = Trace.read(series + '/' +
  network, root_dir)`, keyed by `N{N}_{sample_num}` (`:63-64`).
- Baseline root defaults to `data.EXPTS_DIR`; the layout is `series/network`.

The equivalent new-side logic is
`causaliq-discovery/src/causaliq_discovery/input.py:344-410` (`apply_sampling`),
whose docstring states the ordering is deliberately legacy-compatible: rows,
then names, then variable order.

## 6.5 Compare-mode plumbing that already exists in `causaliq-workflow`

- `cli.py:110-116` `--mode` choice; `cli.py:187-260` error handling and exit
  calls.
- `registry.py:457-465` the mode reaches every action as `context.mode`.
- `status.py:37-42` `IDENTICAL` / `DIFFERENT`, currently unused.
- `docs/architecture/logging_architecture_design.md:100-114` already specifies
  the compare statuses and example lines; `docs/architecture/overview.md:97`
  already advertises `--mode=compare`.
- `workflow/step_runner.py:172-198` pops `output` and decides cache versus file;
  `:232-235` caches only in `run`/`force`; `:98` skips only in `run`.
- `workflow/step_store.py:134-141` `_completion_status`; `:144-166` the
  write-locked writer context.
- `workflow/execution.py:199-205` the per-step fan-out loop.
- `reporting.py:55-79` `StepCounts`, `:125-136` `format_summary`, `:165-182`
  `limit_errors`.
- `cache/workflow_cache.py` public read API: `exists`, `get`,
  `list_entry_summaries`, `get_cache_type`, `get_matrix_schema`,
  `get_matrix_key_order`. Note `open()` initialises schema and WAL, i.e. it
  writes.
- `causaliq-core/src/causaliq_core/metadata.py:39-51` `RESERVED_KEYS` and
  `PROVENANCE_KEYS`, which is the volatility policy's starting point.
- Comparisons available: `causaliq_core/utils/same.py` (`values_same`,
  `dicts_same`, `dists_same`); `graph/pdg.py:276`, `graph/sdg.py:357`,
  `bn/bn.py:430` (`__eq__`, exact on floats).
- Output formats: `causaliq-analysis/.../actions/plot.py:23`
  `_IMAGE_EXTENSIONS`; `.../actions/summarise/request.py:25`
  `_TABLE_EXTENSIONS` (`.csv`, `.tex`, `.md`, `.markdown`, `.db`).
- Policy: `causaliq/docs/development_policy/01-code.md:44-58` — caches are
  disposable and compatibility is added only when a task explicitly requires it.
  This task is that explicit requirement, limited to what §9 states.

## 6.6 Four legacy-fidelity risks (for Stage 2)

1. **The non-resetting draw path.** The human simulator resets only when
   `expertise != 1.0` (legacy `learn/knowledge.py:85-87`, new `:102-104`), yet
   still draws when `partial` is true (`:194`/`:230` and `:209`/`:245`). Those
   draws inherit whatever state the data randomisation left, so the result
   depends on what ran before — i.e. on experiment order.
2. **Thread interleaving** (§6.1): fatal for `--threads>1`, and the reason
   Stage 2 runs serial.
3. **`ordered_nodes()` tie-breaking** for the optimal/worst series (legacy
   `run_learn.py:106` versus new `__init__.py:176`). If the two
   implementations order a partial order differently, these series differ with
   no randomness involved at all. Diff the two implementations on the paper's
   networks before trusting the result.
4. **Names plus deterministic order.** Legacy passes a reference-derived `order`
   straight to `set_order()` even when names were randomised
   (`run_learn.py:100-110`); the new code maps through `orig_to_ext`
   (`input.py:407`). A series combining `var_names` with `var_alpha`/`var_best`/
   `var_worst` can differ. Check the legacy series configs
   (`discovery/experiments/config.py`, `common.py`).

Also verified: **no `set.seed` in the R-generating code** of either the legacy
repo or the new packages, so any stochastic R algorithm is nondeterministic in
both. `hc` given a fixed variable order is deterministic, which is why previous
runs looked stable.

---

# 7. The motivating case: `papers/pdg-merge`

- Seven stage directories under `workflows/`: `01_bnsl`, `02_llm`, `03_fusion`,
  `04_weighting`, `05_ablation`, `06_analysis`, `07_networks`, plus a
  `run-all.yml` and a detailed `workflows/README.md`.
- ~80 workflow files. Outputs are WorkflowCache `.db` files in `results/` (from
  30 KB to 37 MB), CSVs, Markdown assets under `results/assets/`, and `.png`
  plots.
- Stage `03_fusion` consumes `01_bnsl/bnsl-pdgs.db` and `02_llm/llm-pdgs.db`:
  the second is LLM output. Hence §3.3, and hence comparing stage by stage.
- Intermediates sit under `results/intermediate/`, which is not tracked, so
  baselines must be captured deliberately (export plus archive).

---

# 8. Risks and issues

1. **Action determinism dominates.** Compare can only verify what the actions
   make verifiable. Anything depending on iteration order, dict ordering or a
   draw count that varies will show as a difference that is not a regression.
2. **Nondeterministic actions exist in the ecosystem today** (§6.1): the RNG
   defect means randomised workflows are thread-dependent until Stage 3.
   Until then, do not publish numbers from multi-threaded runs of randomised
   workflows; re-run at `--threads=1` if they are going into a paper.
3. **Durations and environment must be ignored, and versions decided.** Without
   that, every package upgrade fails the check.
4. **`result` may already contain timings.** Confirmed in real use:
   `result.timestamp` was the first thing found, differing in 12 of 12
   outputs of one `pdg-merge` stage. The name-based allowlist is the bridge;
   **§3A is the durable answer**, and the census test described in §3.5 is
   deferred (see §10).
5. **Numeric tolerance is a judgement, not a technicality.** Too tight and every
   upgrade fails; too loose and a real regression passes. `values_same` and
   `diffs.nums_diff` give the mechanism; the significant-figure default is the
   policy, and the report should always show the observed maximum deviation.
6. **Graph equality is exact today** (`PDG.__eq__`), so the tolerance-aware
   fallback is required, not optional.
7. **Traces are hostile to naive comparison**; that is precisely why the
   existing diff engine, not a generic comparator, is used for them.
8. **Images cannot be byte-compared** (embedded dates and library versions).
   Default verdict `NOT COMPARABLE`; `.svg` normalisation is a partial fix that
   is itself version-sensitive. Extending `plot` to emit several images is a
   separate `causaliq-analysis` task.
9. **Isolation is the largest correctness risk.** Baseline destruction is
   unrecoverable, hence copy-then-read plus the hash guard, plus the CWD
   limitation being documented.
10. **Reading a "read-only" baseline writes to it.** `WorkflowCache.open()`
    initialises schema and WAL; `_cache_entry_exists` already opens caches this
    way. Never read a baseline in place.
11. **Cost.** Compare re-runs everything: capturing the pdg-merge baselines and
    comparing them is not an everyday operation. For the var-ordering pipeline
    the measured action time is ~138 min at four threads, so compare is a
    release gate, not an inner-loop tool. Use `--param` to shrink matrices in CI.
12. **Key coverage needs a policy.** A key only in the new run, or only in the
    baseline, is a difference; partial stage runs must be declared.
13. **The comparator rules are themselves a compatibility surface.** Version
    them with the metadata schema, and let the census test be the alarm.

---

# 9. Position on backwards compatibility (answer to the question)

- **Phase 1 commits to stream fidelity.** `causaliq_core.utils.random`
  semantics are frozen (Stage 0), and the draw order must not change: rows, then
  names, then order; the human simulator's three draw points. Any change there
  is a migration risk and is tested by the trace diff.
- **Phase 2 commits to semantic reproducibility, not byte identity.** Structure
  exact; numerics to declared significant figures; volatile provenance ignored;
  versions informational in `portable`, compared in `strict`; images not
  comparable. `--strict` gives bit-level checking inside a pinned environment
  for CI.
- **Never promised:** identical graphml, CSV, PNG or metadata bytes across
  Python, numpy, R, matplotlib or pandas upgrades. Saying so explicitly is
  cheaper than chasing it.
- **Baselines are the artefact we keep.** An exported, archived, text-based
  snapshot is the only thing plausibly readable in five years; live caches are
  disposable, as `01-code.md:44-58` states.
- **Comparison tiers:** `portable` default (structure exact, numbers to `N`
  significant figures, versions informational) with `--strict` for CI. This was
  the recommendation in planning; it is open decision 1.

---

# 10. Out of scope, and follow-ups

- **Legacy replication itself** (Stage 2) is a separate task and repo.
- **`causaliq-analysis` multi-format plot output** (`.png` + `.svg` from one
  step): separate Hat 1 task, separate repo.
- **`set.seed` in generated R scripts:** part of Stage 3, only needed for
  stochastic R algorithms.
- **Append-semantics contribution comparison** (the
  `get_output_contribution_key` idea in
  `docs/architecture/logging_architecture_design.md:333-360`): obsolete under
  the version 2 metadata model — propose deleting that section instead of
  implementing it.
- **Per-step tolerance declared in YAML:** impossible without a schema change;
  revisit only if demanded.
- **Volatile-metadata census corpus:** deferred by §3A.9. Capture one real
  `result`/`provenance` block per producing action, assert
  `unknown_result_keys(...) == set()`, so a new field fails the action's own
  build rather than appearing in a paper run. Revisit once the `volatile`
  block has landed and the actions are migrated.
- **A queue-based scheduler for `--threads`:** explicitly rejected for the
  earlier parallel work, because a FIFO queue in matrix order performs worse
  than round-robin (the matrix expands `sample_size` ascending, so a queue saves
  the longest jobs for last). Largest-first ordering was the measured
  improvement. Do not revive it here.

---

# 11. Open decisions

**Decisions are recorded here with the reasoning, so they are not
re-litigated.** Decision 4 is the only one still open, because it belongs to
Stage 2.

1. **Equality profile default.** Settled: `portable`, with `--strict`
   available.
2. **Exogenous default.** Settled: any input resolved from the baseline is
   exogenous and is reported as such; `--reuse GLOB` is deferred.
3. **Trace comparison.** Settled: not compared at all. A trace is a legacy
   artefact, the graphs it produced are what is checked (see
   `docs/architecture/compare_mode_design.md`), and the `trace`
   *parameter* is still isolated because the action opens that cache
   itself.
4. **Stage 2 pilot.** Still open; it belongs to Stage 2.
5. **Parallel guard.** Settled: `--threads>1` is refused in compare mode.
6. **Significant figures.** Settled: 10, matching `dicts_same`.
7. **Exit codes.** Settled: 3 for differences, 1 for every error; the
   documentation's table is corrected rather than a new code invented.
8. **Incomparable outputs.** Settled: "not comparable" is reported and
   never fails a run.

9. **Volatile metadata block.** Settled in §3A: an additive `volatile`
   block, ignored wholesale by compare, plus the self-describing rule. The
   block is named `volatile`, not `timings` or `measurements` (§3A.10 gives
   the reasoning and the rejected names).
10. **Volatility discovery.** Settled: discovered by running the workflow and
    reading the report, not enumerated up front. No census corpus for now;
    it is deferred to §10.
11. **Unclassified fields.** Settled: a difference on a field no rule covers
    **fails** the run, because that failure is the discovery signal this plan
    relies on. The `(unclassified field)` note is the diagnostic.
12. **When the allowlist goes.** Settled: as soon as every action is
    migrated, independent of cache regeneration (§3A.6). Regenerating the
    caches to tidy the metadata is a separate, evidence-preserving step
    (§3A.7).

---

# 12. Starting a new session

## Read first

- `causaliq/docs/development_policy/00-plan.md` … `05-scripts.md` (the package
  `.clinerules` requires them before planning, coding, testing or documenting).
- This file, then the files named in §6 for whichever stage you are starting.

## Conventions that apply

- **Two Hats:** Stage 1 is Hat 1 (feature). No file moves, splits or renames.
  Any debt found is logged, not fixed here.
- **The RNG is frozen** (Stage 0). Do not touch
  `causaliq-core/src/causaliq_core/utils/random.py` in Stage 1.
- Module ≤ ~200 executable statements; functions 5–15 statements (hard max 30);
  nesting ≤ 2; 79-column lines; Google docstrings; British English.
- 100% test coverage; `pytest` only, `pytest-mock` for boundaries; new test
  modules under ~800 lines.
- **LLMs never stage, commit or push.** Edits stay in the working tree for the
  user to commit, one repository per commit.
- Caches are disposable (`01-code.md:44-58`); the compatibility exception is the
  one recorded in §9.

## Suggested first steps for the next session

1. Read §3A. It is the agreed plan and the only open workstream; none of it
   is implemented yet.
2. **`causaliq-core` task (done):** the reserved `volatile` block is in
   0.9.0.dev2 (§3A.4 change list) — additive, no version bump.
3. **This repository (done):** the block is stored, ignored wholesale, and
   the self-describing rule is in `compare/metadata.py`, with tests. Note
   that the rule reads the *baseline's* `volatile` keys too, which an
   un-migrated baseline does not have — that is what makes the migration
   invisible.
4. **`causaliq-analysis`:** run
   `01_bnsl/03_create-bnsl-pdgs-hailfinder.yml` in compare mode, take the
   fields the report names, move each into `volatile`, re-run. Then widen to
   the rest of `01_bnsl`, then to `run-all.yml`.
5. **Stage 1 acceptance:** the gate on 3.12 and 3.14, and a `pdg-merge`
   slice green including the assembled assets
   (`01_bnsl/04_derive-best-dags.yml` and `05_evaluate-best-dags.yml` were
   the cheapest useful pair before the volatile work began).
6. Only then Stage 2 (legacy replication) and Stage 3 (RNG thread
   independence and baseline regeneration), which is what makes results
   invariant at `--threads>1`.

## Verification commands already used in this package

- Full gate: `python scripts/check_ci.py` (`--ci` when running from the shared
  umbrella environment)
- Rules and sizing only: `python scripts/check_ci.py --rules`
- Tests: `python -m pytest -q` (also run via the gate)
- Coverage of a subset: `pytest <paths> --cov=causaliq_workflow`. Never a
  dotted `--cov=causaliq_workflow.compare`: coverage resolves a dotted spec by
  importing it, which breaks the conftest import (see the status note).
- Long runs: `python scripts/run_checked.py --log X --timeout N -- <command>`
  followed by exactly one `python scripts/run_checked.py --wait --log X`.
  Some terminals kill a foreground command when the next one starts, so this
  launch-and-wait pair is the reliable form; treat the exit artefact as the
  result, not a partial log.
- The gate expects the repository's own environment; the shared
  `causaliq/venv/py312` is not accepted by `scripts/run_checked.py` unless the
  repository has its own `venv/` (see `scripts/activate.ps1`).
