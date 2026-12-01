# How it works

## The two systems

- **Single agent**: one call to the single-agent model.
- **Swarm of size N**: the lead model returns a JSON list of up to N subtasks (the whole task as one subtask if it can't be split or the JSON can't be parsed), worker models solve them in parallel threads, the lead model synthesizes. That is 1 + up to N + 1 calls.

Both live in [`swarm_lab/swarm.py`](../swarm_lab/swarm.py). The prompts are in [`swarm_lab/prompts.py`](../swarm_lab/prompts.py).

## Document tasks

A question may carry a `documents` list (`id`, `title`, `text`). These tasks are where delegation can actually remove work from the lead:

- **Single agent**: gets the task and every document in one prompt.
- **Swarm**: the lead sees only document ids, titles and lengths. It assigns documents to workers by id, each worker reads only its own, and the lead writes the final answer from the workers' reports without ever seeing the text.

A run is flagged in the `error` column if the lead leaves documents unassigned. The wording for document tasks is `DOC_PLANNER_NOTE`, `DOC_INDEX` and `DOC_SYNTH_NOTE`.

## Options

| Option | Flag | Config label | What it does |
|---|---|---|---|
| Second round | `--second-round` | `swarm-N-r2` | After the first reports the lead gets one more call. It replies `[]` if the reports are enough, or sends up to N follow-up subtasks to fresh workers, and only then writes the final answer. |
| Structured reports | `--structured-reports` | `swarm-N-sr` | Workers reply with a JSON list of facts, each with `value`, a short supporting `quote` and a `confidence`. The lead reads them as `item \| value \| confidence \| quote` lines. A reply that isn't valid JSON is passed on as plain text. |
| Worker thinking | `--worker-thinking` | | Lets Tenstorrent workers reason before answering. Slower; off by default. |
| Parallel runs | `--parallel-runs N` | | Executes N runs side by side. Faster, but runs share the hardware, so per-run timings are less reliable and the live view shows progress only. |

Both options are also checkboxes on the Setup page. The trace records `rounds`, the follow-up plan under `followup`, each worker's parsed `report`, and `report_stats` counts per confidence level.

**Large swarms**: sizes go up to 128. At most 16 worker calls are in flight at once (`--worker-parallel`, "Workers at once" on Setup), so a bigger swarm works through its subtasks in waves. Set it to what the worker server can batch.

## Grading

Score = fraction of expected keywords found; correct = all found. Matching ignores case and accents and requires whole words, so `Ag` does not match `Agra` and `14` does not match `3.14` or `14.5` (it does match `14.0`). `1,024` matches `1024`. A keyword can list alternatives: `"Persian|Farsi"`.

After changing the rules in [`swarm_lab/grading.py`](../swarm_lab/grading.py), run `python -m swarm_lab regrade` to re-score every saved run.

## Limits and failures

- **Output limits**: Setup's "Local model output limit (tokens)" and the benchmark runner default to 16,384 tokens per local-model call, including reasoning. The general CLI keeps a 4,096 default (`SWARM_LAB_LOCAL_MAX_TOKENS`); override it with `--local-max-tokens`. A capped answer is kept and flagged in the `error` column. Each saved trace records the configured limit.
- **Failures**: a failed LLM call is recorded in the run's `error` column and the experiment continues. A failed worker contributes no output; a failed planner falls back to one subtask.
- **Sequential by default**: only workers inside a swarm run in parallel, so wall-clock time per run is comparable across configs.

## Storage

One row per run in the `runs` table of `results.db`, including the full trace as JSON. Set `SWARM_LAB_DB` to use another file. The schema is the `RUN_COLUMNS` list in [`swarm_lab/storage.py`](../swarm_lab/storage.py).

## Reading results

Results can be broken down by type, difficulty or family, and show:

- **95% confidence intervals** on accuracy (Wilson), as whiskers and table columns. Overlapping intervals mean a gap may be noise.
- **Accuracy by difficulty**, one panel per structure. Where the single-agent line and a swarm line cross is where the swarm starts to pay.
- **Question by question**: on how many questions each swarm scores better, the same, or worse than the single agent in the same experiment.
- **Avg subtasks**: how many subtasks the lead actually created, which shows under- and over-splitting.

The CLI has the same views and filters:

```bash
python -m swarm_lab run --provider mock --core --tier hard --family read-each cross-net
python -m swarm_lab report --by tier        # or: type, family, none
```

## Adding questions

Use the Questions page, or add a line to a `questions*.jsonl` file in `questions/`:

```json
{"id": "p09", "type": "parallel", "task": "…", "expected": ["keyword1", "keyword2"]}
```

- `type` is `parallel` (independent parts), `sequential` (each step depends on the last), `mixed` (several independent multi-step problems), `fan-in` (independent parts, one combined answer), or `cross-doc` (an answer needs facts from more than one document).
- Optional fields: `family`, `size`, `tier` (`easy`, `medium`, `hard`), `core` (a cheaper representative subset) and `documents`.
- Pick expected keywords that do not appear in the task itself, or an answer that restates the question will score as correct.
- Prefer distinctive answers. `7` matches a `7` anywhere in the answer, including step numbers.

## The v3 study

`python scripts/run_study.py` runs the whole default grid in priority order: a strong model alone, a local model alone, then a strong lead with local workers at several swarm sizes. It prints a time and cost estimate first, is safe to interrupt, and continues where it stopped. `--dry-run` prints the plan only and `--mock` rehearses offline. The models and batch sizes are constants at the top of the script.
