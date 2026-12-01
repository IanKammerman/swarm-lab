<p align="center">
  <img src="assets/banner.svg" alt="Swarm Lab: when does a swarm of LLM agents beat a single agent, and at what cost?" width="100%">
</p>

<p align="center">
  <a href="https://github.com/IanKammerman/swarm-lab/actions/workflows/ci.yml"><img src="https://github.com/IanKammerman/swarm-lab/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <img src="https://img.shields.io/badge/python-3.11%2B-3776ab?logo=python&logoColor=white" alt="Python 3.11+">
  <img src="https://img.shields.io/badge/UI-Streamlit-ff4b4b?logo=streamlit&logoColor=white" alt="Streamlit">
  <img src="https://img.shields.io/badge/code%20style-ruff-d7ff64?logo=ruff&logoColor=black" alt="Ruff">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-2ea44f" alt="MIT license"></a>
</p>

<p align="center">
  <a href="#quickstart">Quickstart</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#providers">Providers</a> ·
  <a href="#change-things">Change things</a> ·
  <a href="docs/">Docs</a> ·
  <a href="CONTRIBUTING.md">Contributing</a>
</p>

---

Swarm Lab runs the same questions through **one agent** and through **orchestrator-worker swarms** of different sizes, then compares accuracy, tokens, dollars and time. It is a small, hackable starter kit: about 1,100 lines of engine, a Streamlit UI, and a question set with code-checked answers.

<p align="center">
  <img src="assets/screenshot-results.png" alt="Results page: accuracy by swarm size, accuracy against cost, accuracy by difficulty" width="88%">
</p>
<p align="center"><sub>Results page on the offline mock provider. Mock numbers are generated, not measured.</sub></p>

## Quickstart

No API key needed: the `mock` provider runs offline.

```bash
git clone https://github.com/IanKammerman/swarm-lab.git && cd swarm-lab
python3 -m venv .venv && source .venv/bin/activate
pip install -e .

python -m swarm_lab run --provider mock --core --tier easy --sizes 2 4   # 30 fake runs in a few seconds
streamlit run app.py                                                    # open the UI
```

Then switch to a real model:

```bash
export ANTHROPIC_API_KEY=...
python -m swarm_lab run --provider anthropic --ids read-each-008-a cross-net-008-a --sizes 2   # at most 10 calls
```

The CLI and the Setup page both print the upper bound on LLM calls before anything runs.

## How it works

```mermaid
flowchart LR
    Q([Question]) --> S[Single agent]
    Q --> L1[Lead: plan]
    subgraph Swarm of size N
        L1 -->|up to N subtasks| W1[Worker 1]
        L1 --> W2[Worker 2]
        L1 --> W3[Worker N]
        W1 --> L2[Lead: synthesize]
        W2 --> L2
        W3 --> L2
    end
    S --> G{{Grade}}
    L2 --> G
    G --> DB[(results.db)]
```

- **Single agent**: one call with the task and every document.
- **Swarm of size N**: the lead splits the task into up to N subtasks, workers solve them in parallel, the lead writes the final answer. That is 1 + up to N + 1 calls.
- **Document tasks**: the lead sees only document ids and titles. Workers read the text, so delegation really removes work from the lead.
- **Options**: a second round of follow-up subtasks (`--second-round`) and structured JSON worker reports (`--structured-reports`).
- **Grading**: fraction of expected keywords found, whole-word and accent-insensitive. Public benchmarks use their own official scorers.

Details: [docs/how-it-works.md](docs/how-it-works.md).

## The UI

| Setup | Trace inspector |
|---|---|
| <img src="assets/screenshot-setup.png" alt="Setup page"> | <img src="assets/screenshot-traces.png" alt="Trace inspector page"> |

Five pages: **Setup** (pick models, sizes, questions), **Live run** (watch plan, workers, synthesis), **Results** (charts with 95% confidence intervals), **Trace inspector** (read what every agent said), **Questions** (edit a set in a table).

## Providers

Each role (lead, workers, single agent) can use its own provider, for example a hosted lead with local workers.

| Provider | What it calls | Needs |
|---|---|---|
| `mock` | Offline fake, for trying the UI and tests | Nothing |
| `anthropic` | Claude through the Anthropic API | `ANTHROPIC_API_KEY` |
| `openai` | OpenAI, or any OpenAI-compatible server via `OPENAI_BASE_URL` | `OPENAI_API_KEY` |
| `claude-code` | Claude through the local `claude` CLI and its login | Claude Code installed |
| `ollama` | Local models through Ollama | `ollama serve` |
| `tenstorrent` | A `tt-inference-server` on Tenstorrent hardware | `TT_SERVER_URL` |

```bash
python -m swarm_lab run --provider ollama --lead-provider anthropic --lead-model claude-fable-5-2 --sizes 4 8
```

Setup notes for each one: [docs/providers.md](docs/providers.md).

## CLI

```bash
python -m swarm_lab run --provider anthropic --sizes 2 4 --trials 3 --name first
python -m swarm_lab report --by tier      # or: type, family, none; --all for every experiment
python -m swarm_lab list
python -m swarm_lab regrade               # re-score saved runs after changing the grading rules
python -m swarm_lab run --help            # every flag
```

`--resume EXPERIMENT_ID` continues an interrupted experiment and skips the runs already saved. After `pip install -e .` the same commands are available as `swarm-lab ...`.

## Change things

The engine is the `swarm_lab/` package. Each file has one job.

| To change | Edit |
|---|---|
| Planner, worker, synthesizer and single-agent prompts | [`swarm_lab/prompts.py`](swarm_lab/prompts.py) |
| Swarm structure (add a critic, voting, tools) | `run_swarm()` in [`swarm_lab/swarm.py`](swarm_lab/swarm.py) |
| Add a model provider | [`swarm_lab/providers.py`](swarm_lab/providers.py): one class, one line in `PROVIDERS` |
| Grading rules | [`swarm_lab/grading.py`](swarm_lab/grading.py) |
| Default models, prices, token limits | [`swarm_lab/config.py`](swarm_lab/config.py) |
| Summary statistics and the CLI report | [`swarm_lab/analysis.py`](swarm_lab/analysis.py) |
| A UI page | [`swarm_lab/ui/`](swarm_lab/ui): one module per page |

<details>
<summary><b>Full project layout</b></summary>

```text
app.py                      Streamlit entry point
swarm_lab/
  config.py                 paths, default models, prices, limits
  prompts.py                every prompt the agents see
  providers.py              Anthropic, OpenAI, Claude Code, Ollama, Tenstorrent, mock
  swarm.py                  run_single() and run_swarm(): the systems under test
  grading.py                keyword grading
  benchmark_scoring.py      official scorers for the public benchmark sets
  questions.py              load, validate, save question sets
  experiment.py             ExperimentConfig and run_experiment()
  storage.py                SQLite: one row per run, full trace as JSON
  analysis.py               accuracy, confidence intervals, cost, head-to-head
  cli.py                    python -m swarm_lab
  ui/                       one module per UI page
questions/                  question sets (JSON Lines)
scripts/
  make_questions.py         generate the default set and check every answer
  run_study.py              the whole v3 study, in priority order, resumable
  setup_benchmarks.py       download and prepare public benchmark subsets
  run_benchmarks.py         preview or run a benchmark comparison
  optbench.py               OptimizationBench: fetch, list, plan
  optbench_agent.py         run an agent or a swarm on an OptimizationBench task
benchmarks/                 benchmark guide and manifests (data is downloaded, not committed)
deploy/                     optional single-instance AWS deployment
tests/
```

</details>

## Questions

The default set, [`questions/questions_v3.jsonl`](questions/questions_v3.jsonl), is a document grid: 60 tasks in 10 families, with 8 to 128 documents each. `python scripts/make_questions.py` regenerates it and re-derives every answer with an independent checker; `--seed N` gives a new draw.

Add your own on the Questions page, or drop a `questions*.jsonl` file into `questions/`:

```json
{"id": "p09", "type": "parallel", "task": "…", "expected": ["keyword1", "keyword2|alternative"]}
```

Subsets of four public benchmarks (LongBench v2, MuSiQue, RULER, LiveBench) and an OptimizationBench harness are also supported: see the [benchmark guide](benchmarks/README.md).

## Before trusting a number

- **Mock numbers are fake.** The mock provider reads the answer key and drops keywords at random so the UI has data.
- **Keyword grading is lenient.** An answer that lists the right keyword next to a wrong one still scores. Read traces for any surprising result.
- **Variance is real.** One trial per config is not evidence. Use 3 to 5 trials and look at the confidence intervals.
- **Output tokens include thinking tokens** on models that reason before answering.

## Docs

- [How it works](docs/how-it-works.md): swarm mechanics, options, storage, reading results, adding questions
- [Providers](docs/providers.md): Ollama, Tenstorrent, Claude Code, mixing providers, comparing models
- [Experiment ideas](docs/experiment-ideas.md): five next experiments to try
- [Public benchmarks](benchmarks/README.md): LongBench v2, MuSiQue, RULER, LiveBench, OptimizationBench
- [AWS deployment](docs/deploy-aws.md): the UI on one EC2 instance behind an SSH tunnel

## Contributing

Issues and pull requests are welcome. [CONTRIBUTING.md](CONTRIBUTING.md) has the five-minute setup; `pytest` and `ruff check .` run offline with no keys.

## License

[MIT](LICENSE). The public benchmarks keep their own licenses; their code and data are downloaded on request, not redistributed here.
