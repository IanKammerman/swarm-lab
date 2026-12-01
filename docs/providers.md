# Providers

Pick a provider on the Setup page or pass `--provider` on the CLI. Mock mode needs no key.

```bash
export ANTHROPIC_API_KEY=...
export OPENAI_API_KEY=...
```

Default models are `DEFAULT_MODELS` in [`swarm_lab/config.py`](../swarm_lab/config.py). Change them there or per run with `--lead-model`, `--worker-model` and `--single-model`. Prices for the dollar columns are `PRICES` in the same file.

## Mixing providers

Each role can use its own provider: set the Lead, Workers and Single agent provider boxes on Setup, or pass `--lead-provider`, `--worker-provider`, `--single-provider`. Example: a hosted lead with local workers.

```bash
export ANTHROPIC_API_KEY=...
python -m swarm_lab run --provider tenstorrent --lead-provider anthropic --lead-model claude-fable-5-2 --sizes 4 8
```

## Comparing models

Results accepts several experiments at once. When they use different models, configs are labelled with their models, so a three-way comparison is two experiments selected together:

```bash
# 1. cheap model alone, and a swarm made only of the cheap model
python -m swarm_lab run --provider tenstorrent --core --sizes 4 16 --trials 3
# 2. strong model alone, and a swarm with a strong lead and cheap workers
python -m swarm_lab run --provider tenstorrent --lead-provider anthropic --lead-model claude-fable-5-2 \
    --single-provider anthropic --single-model claude-fable-5-2 --core --sizes 4 16 --trials 3
```

## Local models with Ollama

Pick `ollama` (UI) or pass `--provider ollama` (CLI). No key is needed. The app talks to Ollama at `http://localhost:11434`; set `OLLAMA_BASE_URL` to point elsewhere. The Setup page lists your installed models. From the CLI, name them:

```bash
python -m swarm_lab run --provider ollama --lead-model llama3.2 --worker-model llama3.2 --ids read-each-008-a cross-net-008-a --sizes 2
```

Ollama may queue parallel requests (see its `OLLAMA_NUM_PARALLEL` setting), so swarm timings can understate what true parallelism would give.

## Claude without an API key

The `claude-code` provider calls Claude through the local `claude` command line, using whatever login it already has. No `ANTHROPIC_API_KEY` is needed. Each call adds a few hundred tokens of Claude Code overhead to the input count, and usage is drawn from that login.

```bash
python -m swarm_lab run --provider ollama --lead-provider claude-code --lead-model claude-fable-5-2 --ids read-each-008-a --sizes 2
```

## Models on Tenstorrent hardware

Pick `tenstorrent` (UI) or `--provider tenstorrent` (CLI). It talks to a [`tt-inference-server`](https://github.com/tenstorrent/tt-inference-server) started with `--no-auth`, at `http://localhost:8000` by default (set `TT_SERVER_URL` to change it, `TT_API_KEY` if auth is on). The server serves one model, so lead, workers and single agent all use it.

```bash
# on the Tenstorrent machine
python3 run.py --model meta-llama/Llama-3.1-8B-Instruct --tt-device p300x2 --workflow server --docker-server --no-auth
# on this machine: forward the port, then run
ssh -L 8000:localhost:8000 user@tenstorrent-host
python -m swarm_lab run --provider tenstorrent --ids read-each-008-a cross-net-008-a --sizes 2
```

### QuietBox start-up sheet

Qwen 3.8 27B on a QuietBox serves 16 requests at once at about 8 tokens per second each, with a 262,144-token context.

```bash
# 1. On this machine: open the port forward and leave this session open
ssh -L 8000:localhost:8000 user@tenstorrent-host

# 2. In that session, on the QuietBox: start Qwen. --disable-metal-timeout is required.
cd ~/tt-inference-server && nohup python3 run.py --model Qwen/Qwen3.8-27B --tt-device p300x2 \
    --workflow server --docker-server --no-auth --disable-metal-timeout > ~/qwen_start.log 2>&1 < /dev/null &
tail -f ~/qwen_start.log          # Ctrl-C stops the tail, not the server; loading takes several minutes

# 3. On this machine: check health (200 means ready) and see which model is served
curl -s -o /dev/null -w '%{http_code}\n' http://localhost:8000/health
curl -s http://localhost:8000/v1/models

# 4. Run the study
python scripts/run_study.py
```

If requests hang or the server will not start, reset the chips on the QuietBox and start again from step 2:

```bash
docker ps -q --filter name=tt-inference-server | xargs -r docker stop
tt-smi -r        # resets all four chips; if "command not found": source ~/.tenstorrent-venv/bin/activate
tt-smi -ls       # all four p300c rows should be listed again
```

## Adding a provider

1. Write a class in [`swarm_lab/providers.py`](../swarm_lab/providers.py) with `complete(self, model, system, user, role=None)` returning an `LLMResponse`. An OpenAI-compatible server only needs a subclass of `OpenAIProvider` with its own `base_url`.
2. Add it to the `PROVIDERS` dict in the same file.
3. Give it default models in `DEFAULT_MODELS` in [`swarm_lab/config.py`](../swarm_lab/config.py), and add it to `FREE_PROVIDERS` if it runs on your own hardware.
4. Add its name to the `PROVIDERS` list in [`swarm_lab/ui/common.py`](../swarm_lab/ui/common.py) so it shows on the Setup page.
