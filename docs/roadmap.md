# CausalIQ Workflow - Development Roadmap

**Last updated**: December 4, 2026

This project roadmap fits into the [overall ecosystem roadmap](https://causaliq.org/projects/ecosystem_roadmap/)

## 🚧  Under development


### Release 0.7.0 - Parallelism and Reproducibility

Enable the matrix jobs of a workflow step to run in parallel

**Scope**:

- ✅ **Parallel job execution** - `cqflow run --threads N` (or
  `CAUSALIQ_THREADS`) shares the matrix jobs of one workflow step between
  N workers, dispatched round-robin, and reports results in matrix order
  whatever order the jobs finish in
- 🚧 [**`compare` mode**](current_task.md) for reproducibility, including
  `volatile` metadata: the envelope block plus the comparison rule, so an
  action-measured clock is never mistaken for a result

## ✅ Previous Releases

### v0.6.0 Paremeterised Sub-workflows [December 2026]

- **single object type** for  workflow caches
- **PRODUCE, MAP and AGGREGATE** become the only ActionPatterns
- **improved performance** for aggregation#
- **sub-workflows** so that one workflow may call another with parameters
- **standardise provenance metadata**
- **improve log messages** including immediate flush to output
- **different key schemas** supported for input caches
- **[describe_cache](current_task.md)** command to provide overview of workflow cache


### v0.5.0 Multi-step Workflows [April 2026]
- **Multi-step workflows**
- **matrix nulls** as wildcards

### v0.4.0 Conservative Execution [March 2026]

- **Formalised action patterns**: creation, update, aggregation
- **Conservative execution** to skip work if results exist.

### v0.3.0 Aggregation Workflows [March 2026]

- **Matrix-driven aggregation** processing for multi-source workflows.

### v0.2.0 Knowledge Workflows [February 2026]

- **LLM graph generation** in workflows
- **Workflow caches** for storing results

### v0.1.0 Workflow Foundations [February 2026]

- **plug-in actions frameaork**
- **basic workflow**
- **CLI support**


## 🛣️ Upcoming Implementation


### Release 0.8.0: Runtime Estimation and Indicators

Runtime estimation and intelliegnt parallelism

**Scope**:

- estimate runtime
- progress indicators




## 🚀 Possible Future Features


**Production Features:****

- 📋 **Workflow queuing** - CI-style runner management
- 📊 **Monitoring dashboard** - Real-time execution tracking  
- 🗺 **Artifacts & caching** - Persistent storage, result reuse
- 🔒 **Security & isolation** - Secrets management, containers
- 📈 **Performance optimization** - Resource limits, scheduling

**Research Platform:**

- 🤖 **LLM integration** - Model averaging, hypothesis generation
- 🌐 **Web interface** - Browser-based workflow designer
- 🚀 **Cloud deployment** - AWS/GCP/Azure runners
- 👥 **Collaboration** - Multi-researcher workflows
- 📚 **Publication workflows** - Reproducible research outputs

**Advanced Capabilities:**

- **Workflow marketplace** - Sharing and discovering research workflow templates
- **Interactive notebooks** - Jupyter integration with workflow execution
- **Multi-machine execution** - Distributed workflows across compute clusters
- **AI-assisted optimization** - Automated hyperparameter and workflow tuning
- **Integration ecosystem** - Plugins for major research tools and platforms

---

*This roadmap leverages Git commit history for completed work, provides detailed
release-based planning for upcoming functionality, and outlines future possibilities.*