# Public benchmark pilots

Four public benchmarks are installed for single-agent versus swarm comparisons.
Each has **30 pilot and 30 disjoint holdout questions**, selected with seed 42.
The `questions/questions_benchmark_*` files appear automatically in Swarm Lab's Setup page.
Use pilot for prompt tuning and reserve holdout for the final comparison.

| Set | Prepared coverage | Score / accuracy |
| --- | --- | --- |
| [LongBench v2](https://github.com/THUDM/LongBench) | Sample from five eligible domains; original context and options retained. Source context + question + choices limited to 100,000 UTF-8 bytes; this excludes code-repository tasks. | Official answer parser; multiple-choice accuracy. |
| [MuSiQue](https://github.com/StonyBrookNLP/musique) | Answerable development split, sampled across hop counts; original passages retained. | Official answer F1 as score; normalized exact match as accuracy, including answer aliases. |
| [RULER](https://github.com/NVIDIA/RULER) | Official variable tracking (`vt`), common-word extraction (`cwe`), frequent-word extraction (`fwe`) generators at 4,096 / 16,384 / 32,768 tokens under `cl100k_base`. | Official case-insensitive substring recall; accuracy means all references found. |
| [LiveBench](https://github.com/LiveBench/LiveBench) | Public 2024-11-25 reasoning snapshot: spatial, zebra puzzles, web of lies v2. | Official task graders, including partial credit; accuracy means full credit. |

These are **Swarm Lab adaptations, not full official leaderboard evaluations**.
LongBench and RULER single agents receive the original rendered prompt; swarms
receive losslessly split source chunks (1,500 words by default). MuSiQue workers
receive original passages with titles, without supporting-passage labels or gold
decompositions. Its last `Final answer:` line is extracted before official answer
scoring. Support-evidence and unanswerability metrics are not included. LiveBench
uses its unchanged single-turn prompts; coding, tool environments and other
categories are outside this pilot. Its public snapshot is older than the current
leaderboard. RULER lengths are fixed experimental controls, not Qwen-token counts.

## Run

From the project folder, with the SSH tunnel to the QuietBox open:

```bash
source .venv/bin/activate
export TT_SERVER_URL=http://localhost:8000

# Preview: 5 questions, Qwen alone, Fable alone, Fable + 4 Qwen workers.
python scripts/run_benchmarks.py

# Execute that comparison. This uses your Claude login for Fable calls.
python scripts/run_benchmarks.py --benchmark longbench --limit 5 --sizes 4 --execute

# Qwen alone, with no Fable calls:
python scripts/run_benchmarks.py --benchmark musique --mode qwen --limit 5 --execute

# Preview the full prepared holdout, 3 trials, two swarm sizes:
python scripts/run_benchmarks.py --benchmark longbench --split holdout --limit 0 --sizes 4 16 --trials 3

# Offline integration run; fake accuracy, separate benchmarks/mock-results.db:
python scripts/run_benchmarks.py --benchmark livebench --limit 1 --mock
```

`--benchmark` accepts `longbench`, `musique`, `ruler`, or `livebench`.
`--mode all` (default) runs Qwen alone, Fable alone, and mixed swarms. `mixed`
runs the Fable baseline plus mixed swarms; `fable` and `qwen` run only that single
model. Add `--second-round` for follow-up worker calls. The runner is plan-only
unless `--execute` or `--mock` is supplied. It verifies the question-file hash
and checks the served Qwen model before real Qwen runs.

The benchmark runner and UI default to 16,384 local output tokens per call, including
reasoning. Adjust `--local-max-tokens` or Setup's "Local model output limit (tokens)"
if an answer is truncated. A higher limit can increase runtime and must leave room
for the input within the model's context window. Use a new experiment when changing
budgets; resuming an old experiment skips its already-saved truncated runs.

Real results go to the existing `results.db` and appear in Results / Trace inspector.
Qwen-alone and Fable/mixed runs are separate experiments; select both in Results
for the three-way comparison. The mixed experiment contains its own Fable baseline.
The UI can also run any prepared set directly: choose the corresponding question
file on Setup and select providers for each role. Imported question snapshots are
read-only on the Questions page. Trace inspector shows scorer, source ID and metrics.

Dollar totals retain Swarm Lab's existing accounting: local Qwen hardware is counted
as free, and Claude login cache-write costs are omitted. Compare accuracy and costs
within a benchmark; F1, recall and LiveBench partial-credit scores are different metrics.
Use several trials and report errors/truncations separately. None of these harder
tasks guarantees a swarm advantage.

## Rebuild and audit

```bash
pip install -e ".[benchmarks,dev]"
python scripts/setup_benchmarks.py --download
pytest
```

The setup command downloads data/source code and generates question files; it never
calls a model. Default LongBench download is approximately 465 MB. Downloaded data,
sources, tokenizer caches and generated question files are ignored by Git. Source
licenses remain with each repository in `benchmarks/vendor/`. MuSiQue data is CC BY 4.0.

Repository commits are pinned in `scripts/setup_benchmarks.py`. Dataset SHA-256 checks reject
changed upstream snapshots rather than silently changing the experiment. Each split's
manifest records source commits, source-data hashes, generation options, selected IDs,
family counts and the resulting question-file hash. Rare domains can be absent from
one split; inspect the manifests before making domain-level comparisons. Saved run traces retain the
evaluation metadata and parsed result; `python -m swarm_lab regrade` selects the right scorer
without changing older custom sets to benchmark grading.

Regeneration replaces the prepared question files. Before changing seed, lengths or
sampling options, preserve the old manifests and question files for ongoing studies.
For a larger study, use `--count N` (N per split), `--seed`, `--chunk-words`,
`--max-input-bytes`, or `--ruler-lengths`. Sampling is balanced across domains/tasks,
not selected on Fable's mistakes. The conservative LongBench byte filter avoids silent
truncation; longer inputs need an explicit context-budget review for each role.

The setup installs just the dependencies needed for these subsets and scorers. It
does not install LiveBench's full coding/Docker environment or alter the QuietBox server.

## OptimizationBench

[OptimizationBench](https://github.com/replit/optimization-bench) (Apache-2.0) is pinned
at release `optimbench-v1.0.0`, commit `c119e10b36b8`. It has 14 tasks on bzip2, Black, Git,
Goldmark, jq, NumPy, Ruff, serde_json, SQLFluff, sqlfmt, SQLGlot, SQLite, Terser and XZ.
An agent gets a task's container image and its `instruction.md` for two hours; a separate
judge rebuilds the agent's source, checks every output against the original on public and
held-out inputs, and reports a conservative wall-clock speedup.

```bash
python scripts/optbench.py fetch                 # no model calls; keeps about 1 MB
python scripts/optbench.py list                  # tasks, images (pinned by digest), budgets
python scripts/optbench.py show bzip2-codec      # the instruction an agent receives
python scripts/optbench.py preflight             # can this machine run an agent container?
python scripts/optbench.py plan bzip2-codec      # container and scoring commands for one task
```

`fetch` keeps each task's instruction, README, `task.toml` and `release.json`, plus the
upstream docs and agent-runner scripts, in `benchmarks/vendor/optimization-bench/`. It
leaves out the verifiers, the judge and the inputs (about 16 GB in Git LFS): an agent must
not see them, and scoring needs a full upstream clone anyway.

### Running an agent or a swarm

```bash
# containers on a Linux x86-64 box, this script and the model calls here
export DOCKER_HOST=ssh://user@linux-box
python scripts/optbench_agent.py bzip2-codec --mode single --agent fable     # Fable alone (Claude Code)
python scripts/optbench_agent.py bzip2-codec --mode single --agent qwen      # Qwen alone
python scripts/optbench_agent.py bzip2-codec --mode swarm --workers 4        # Fable lead, 4 Qwen workers
python scripts/optbench_agent.py bzip2-codec --minutes 10                    # a rehearsal, not a benchmark run
```

Every container gets the task's limits (8 CPUs, 16 GiB, no network) and only its
`instruction.md`. Each mode gets the same wall-clock budget, the task's own two hours
unless `--minutes` says otherwise.

- **Fable** is Claude Code on this machine with one permitted tool: a script that runs a
  command inside the container.
- **Qwen** is asked for one shell block at a time and shown the output (`SHELL_SYSTEM`).
- **Swarm**: the Fable lead reads the instruction and a file survey and hands out up to N
  optimizations. Each Qwen worker tries one in a private container for half the budget
  (`--worker-share`) and returns a patch and a note. The lead then merges the patches in a
  fresh container and verifies the result with the time that is left. Workers run one at a
  time unless `--worker-parallel` is raised; each wants the task's 8 CPUs.

A run is saved under `benchmarks/optbench-runs/<run>/`: `source/` is the submission (the
project directory at the deadline), `run.json` has tokens and summaries, and the `.jsonl`
files hold every command and its output. Nothing is scored here and nothing goes into
`results.db`. To score, follow step 2 of `python scripts/optbench.py plan TASK` on the scoring
machine. Only Google Cloud `c4-standard-32` gives a claimable score; any other machine
runs the full evaluation and reports `claimable: false`.

Tested so far (19 November): all three modes end to end on a small made-up task in local
Docker, with real Fable and Qwen. **Not yet run on any real OptimizationBench image**, so
expect first-run fixes: the harness assumes `timeout`, `cp`, `diff` and `patch` exist in
the image. Five tasks (jq, serde_json, sqlfmt, SQLGlot, Terser) need their public inputs
fetched on the Docker host and passed with `--inputs DIR`. `--platform linux/amd64` runs
the images under emulation on an ARM Mac, which is far too slow for these workloads.
