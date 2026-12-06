# Parallel Job Execution

## Overview

A workflow defines a matrix and a sequence of steps. Execution is
**step-major**: every matrix job runs the first step, then every job runs
the second step, and so on. The jobs of one step are therefore
independent, and `causaliq-workflow` shares them between a fixed number
of workers given by `--threads`.

```text
step 1:  job 0  job 1  job 2  job 3      <- jobs shared round-robin
step 2:  job 0  job 1  job 2  job 3
step 3:  (single-run step: job 0 only)
```

Step-major ordering is what makes several behaviours correct:

- a step that writes no workflow cache (a plot or a summary) runs once,
  after every matrix job of the previous step has produced its entry;
- an aggregation step reads a cache that is complete for the run, so the
  memoised entry index is built once instead of being invalidated as
  each job writes;
- steps within one job still see each other's outputs, because each job
  keeps one `_JobState` (including `steps.<name>.outputs`) across the
  whole step loop.

## Mechanism

`concurrent.futures.ThreadPoolExecutor`, one pool per step fan-out.

| Option | Read data once | CPU parallelism | Cache writes |
| ------ | -------------- | --------------- | ------------ |
| Threads (chosen) | Yes - module caches are shared | Wherever the GIL is released, which is where causal discovery spends its time (the R session and `causal-cmd` run out of process) | One in-process lock per cache file |
| Processes | No - once per worker | Yes, everywhere | Separate token dictionaries per process, needing file locks |
| Free-threaded CPython | Yes | Yes | As for threads |

A pool is created for one fan-out and shut down when it completes, so a
workflow called from a worker thread starts its own pool instead of
waiting on an exhausted one. A run can therefore own more threads than
it was given; what it never exceeds is the number of actions running at
once, which is capped separately.

## Threads and Real Work

A workflow that calls another runs the callee on the calling worker, so
each nesting level brings its own pool: `threads` per level, multiplying
when a call step runs once per matrix job. Most of those threads then
stand blocked waiting for the level below, which is why the requested
number would otherwise describe threads created rather than work done.

One `ActionLimiter` on the executor caps that instead. It holds a
run-wide semaphore of `threads`, taken around each action call and
released before the result is stored, so exactly `threads` actions run at
any moment, at any depth. A caller blocked on a sub-workflow holds no
slot, so the work it waits for can always start, and a thread that
already holds a slot takes another without waiting, so an action that
starts nested work cannot deadlock against the cap.

Computing the maximum nesting depth up front, and inflating the thread
count to compensate, was rejected. The depth is not always knowable
before a run - a call target may be templated, and a call step may run
for only some matrix values - and inflating the count leaves the parent
threads idle waiting rather than busy working, so no single multiplier
makes the requested number the number of threads doing real work.

A low count only ever makes a run slower. A slot is held while an action
runs and nothing else, a caller waiting on a sub-workflow holds none, and
an action cannot start another run of the same executor, so
`--threads=1` performs exactly the same work one action at a time and the
limit cannot block a run for ever. Only a value that means no parallelism
at all - zero or negative - is rejected, because it describes a mistake
rather than a slower run.

## Dispatch

`workflow/parallel.py` shares job indices between the workers
round-robin (`job_batches`), so each worker receives the same number of
jobs, plus one more for the earlier workers when the count does not
divide evenly. The dispatch is deliberately simple and deterministic; a
later cost model (estimated from network size and algorithm, for
example) can replace the index arithmetic without changing the caller.

Results are written into a pre-allocated list by job index, so the
result order is the matrix order whatever order the jobs finish in. A
failing job stops its worker at the next job boundary, and the error of
the lowest-numbered failed job is re-raised once the workers have
returned, so a parallel step reports the same exception a serial step
would.

`threads=1`, a dry run, or a step with a single job runs the jobs in
sequence in the calling thread, which is the previous behaviour exactly.

## Logging

Messages are grouped per job-step rather than per line. Each job-step
buffers its messages and releases the whole block, in order, the moment
that job-step is ready - including when it failed, because the release
happens in a `finally`. A called workflow buffers into the calling
step's block, so a workflow call reads as one `CALLING` ... child steps
... `COMPLETED` group.

The effect is that the messages of two jobs are never interleaved, while
the order in which job blocks appear is the order in which they
finished. A serial fan-out still writes each message as it happens, so
the real-time `RUNNING` line and earlier output are unchanged. Each line
carries the local time at which it was produced rather than the time its
block was released, so a block that appears on completion still shows
when its action really started and stopped, and the `detail` fragment of
a completed step holds its elapsed time.

## Workflow Cache Safety

Two connections writing one cache at once are unsafe for three reasons:

- `TokenCache` keeps an in-memory token dictionary per connection and
  inserts each new token with a plain `INSERT`, so a second writer that
  has not seen the token raises a uniqueness error;
- the reserved configuration entry (cache type, matrix keys, key order)
  is rewritten from a value read earlier, so the last writer would win;
- opening a cache initialises its schema and moves a new file into
  write-ahead logging, both of which need the file exclusively, so two
  workers opening the same new cache at once see `database is locked`.

The executor therefore takes a per-file lock
(`parallel.cache_write_lock`) for both the open and the store, and writes
through a connection opened inside it. The action itself never holds the
lock, so structure learning still runs in parallel; only the open and the
store, which are milliseconds, are serialised.

Note that this lock is in-process. Two separate `cqflow run` processes
writing the same cache are not protected by it; `causaliq-core` makes that
safe instead, by adding a token only when it is absent, waiting on a lock
another connection holds (`PRAGMA busy_timeout`) and retrying the switch
to write-ahead logging.

## Cost

The lock is only ever held for an open or a store, never for an action,
so the serialised part of a run is one cache open and one transaction per
entry. Measured on a development machine (Python 3.12, Windows):

| Operation | Cost |
| --------- | ---- |
| write lock, acquire and release | 3.5 µs |
| cache open and close | 3.7 ms |
| store one entry | 3.6 ms |

A synthetic 8-job, 2-step workflow whose action releases the GIL for
20 ms per call, which is what a learner that runs out of process looks
like, went from 0.376 s to 0.097 s with four workers (3.9x) without a
cache output, and from 0.418 s to 0.162 s with one entry written per job
(2.6x). The difference is the 16 serialised stores, which are partly
hidden behind other jobs' actions.

With realistic actions the serialised share is negligible: sixteen
entries at about 7 ms is a tenth of a second against minutes of
structure learning, so the speedup approaches the number of workers.
Jobs that write different caches never wait for one another at all, and
a cache open is amortised once per step per job.

## Reading Shared Data Once

Structure learning reads its input file once per run at the maximum
sample size required by the matrix, and samples it down per job
(`causaliq_discovery.data_cache`). Sampling and randomisation mutate the
in-memory object, so a shared object cannot be used by two jobs at once.
The cache therefore hands each caller its own working copy
(`NumPy.copy_working_state()`), which shares the data array but not the
sample size, working sample or value counts. The file is still read once
and held once.

## Command Line

```bash
cqflow run experiment.yml --mode=run --threads=4
```

`CAUSALIQ_THREADS` supplies the default. Memory grows with the number of
workers, because each holds its own sample window over the shared data.

## Future Work

- a duration estimate per job, so a slow network does not leave a worker
  idle while the others finish;
- a process pool (or a free-threaded interpreter) behind the same
  `run_tasks` seam;
- GPU execution for the algorithms that support it.
