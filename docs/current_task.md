# Parallel Step Execution

Workflows should already be executing each workflow step in sequence.
That is, if a workflow defines a matrix and has several steps, all the
matrix entries for the first step (say causal-discovery) should be completed
before moving onto performing all matrix entries for the second step 
(for example, evaluation) and so on.

We now wish to parallelise the execution of jobs **within a step** so that,
for example, multiple structure learning "threads" can run in parallel
which are working on different matrix keys (e.g. with different network or sample sizes
or algorithm).

Some points:

- initially this would just make use of parallelism provided by multi-CPUs but might **later** be extended to GPUs **if that were feasible**
- we will have to ensure that the approach doesn't corrupt the sqllite-based workflow caches (it would be interesting to know if manually setting off multiple workflows in parallel would corrupt the cache in the current implementation)
- we want to maintain the functionality now whereby the data file for structure learning is read just once for (this is a specific point for structure learning)
the maximum required sample size for each network
- the number of threads would be specified initially as a CLI `threads` parameter on the causaliq-flow `run` command
- this must work when one workflow calls another
- initially the allocation of 'jobs' to available 'threads' can be simple - just on a 'round-robin' basis. We envisage that later work might have a means of estimating how long each job would take (for structure learning
this could be based on network size, algorithm etc)
- I am using the word 'threads' here loosely - you can suggest the actual Python mechanism on which this is used
- please make use of available Python functionality



