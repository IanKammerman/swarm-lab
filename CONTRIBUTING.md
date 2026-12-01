# Contributing

Thanks for wanting to improve Swarm Lab. Small, focused pull requests are the easiest to review.

## Setup

```bash
git clone https://github.com/IanKammerman/swarm-lab.git && cd swarm-lab
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
```

## Check your change

```bash
ruff check .                                           # lint
pytest                                                 # offline, no keys, a few seconds
python -m swarm_lab run --provider mock --core --tier easy --sizes 2
streamlit run app.py                                   # if you touched the UI
```

Point `SWARM_LAB_DB` at a scratch file to keep test runs out of your real `results.db`:

```bash
export SWARM_LAB_DB=/tmp/scratch.db
```

Tests for the public benchmark sets skip themselves until you run `python scripts/setup_benchmarks.py --download` (about 500 MB; see [benchmarks/README.md](benchmarks/README.md)).

## Where things live

| To change | Edit |
|---|---|
| Prompts | `swarm_lab/prompts.py` |
| Swarm structure | `run_swarm()` in `swarm_lab/swarm.py` |
| Providers | `swarm_lab/providers.py` ([how to add one](docs/providers.md#adding-a-provider)) |
| Grading | `swarm_lab/grading.py` |
| Models, prices, limits | `swarm_lab/config.py` |
| UI pages | `swarm_lab/ui/` |
| Default question set | `scripts/make_questions.py`, then regenerate |

## Guidelines

- **Keep comparisons fair.** A change to the swarm should not quietly change the single-agent baseline, and a provider must never swap models silently.
- **Record what ran.** New options belong in `ExperimentConfig` and in the saved trace, with a distinct config label (like `-r2` and `-sr`) so old and new runs never mix.
- **Add a test** in `tests/test_core.py` for new parsing, grading or runner behaviour. It must run offline with the mock provider.
- **Regenerate, don't hand-edit**, `questions/questions_v3.jsonl`: change `scripts/make_questions.py` so the answer checker still covers every question.
- **Comments explain why**, not what. Prefer a clearer name over a comment.
- **Report results honestly**: several trials, confidence intervals, and errors or truncations listed separately.

## Reporting a bug

Open an issue with the command you ran, the provider and models, and the `error` column or traceback. A saved trace from the Trace inspector helps a lot.
