"""Run one agent, or a lead with workers, on an OptimizationBench Task.

    python scripts/optbench_agent.py bzip2-codec --mode single --agent fable
    python scripts/optbench_agent.py bzip2-codec --mode single --agent qwen
    python scripts/optbench_agent.py bzip2-codec --mode swarm --workers 4
    python scripts/optbench_agent.py bzip2-codec --minutes 10        # a short rehearsal, not a benchmark run

Containers run wherever Docker points: set --docker-host ssh://user@linux-box (or DOCKER_HOST)
to keep them on a Linux x86-64 machine while this script and the model calls stay here.
The source left in the container at the deadline is saved under benchmarks/optbench-runs/
with the commands to score it. This script never scores.
"""

import argparse
import json
import os
import re
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import optbench
from setup_benchmarks import BASE

import swarm_lab as lab

RUNS = BASE / "optbench-runs"
FABLE = "claude-fable-5-2"
OUTPUT_LIMIT = 6000  # characters of command output shown to a model
KEEP_TURNS = 30      # recent command/output pairs a shell agent keeps in view


# ============================================================================
# PROMPTS
# ============================================================================

SHELL_SYSTEM = (
    "You are working inside a Linux container through a shell. To act, reply with a short note and "
    "exactly one fenced block:\n```sh\n<commands>\n```\n"
    "Each block runs in a fresh `sh` in {cwd}; only files persist between blocks. Long output is cut in "
    "the middle. Write files with heredocs. You have {minutes:.0f} minutes; the source left in the "
    "container when time runs out is your submission, so keep it building and correct at all times.\n"
    "When you are finished, reply with a summary and no block."
)
CLAUDE_NOTE = (
    "\n\n---\nThe container is not this machine. Reach it only by running `./box '<shell command>'`, "
    "which runs the command inside the container in {cwd}. Standard input is passed through, so write "
    "files with `./box 'cat > path' <<'EOF'`. Do nothing on this machine itself. You have {minutes:.0f} "
    "minutes; the source left in the container when time runs out is your submission."
)
PLAN_SYSTEM = (
    "You are the lead of a team speeding up a library. Below are the task and a survey of the source. "
    "Give at most {n} workers one optimization each to try, in parallel, each in a private copy of the "
    "source. Pick ideas that touch different code where possible, and say which files and functions to "
    "start from. Each worker returns a patch and a note; you will combine the patches afterwards.\n"
    'Reply with only a JSON list of strings, e.g. ["subtask 1", "subtask 2"].'
)
WORKER_GOAL = ("{instruction}\n\n---\nYou are one of several workers. Try this one optimization and nothing "
               "else:\n{idea}\n\nCheck your change with the build and check commands above. Your final "
               "summary should say what you changed and what speedup you measured.")
MERGE_GOAL = ("{instruction}\n\n---\nYou are the lead. Your workers each tried one optimization in a private "
              "copy of the source. Their patches are in /tmp/patches (apply from {cwd} with `patch -p1 < "
              "file` or `git apply`) and their notes follow. Combine whatever is correct and faster, fix conflicts, verify "
              "with the build and check commands, and leave the best correct source in place.\n\n{notes}")


# ============================================================================
# CONTAINER
# ============================================================================

class Box:
    """One Task container, with the limits the benchmark requires."""

    def __init__(self, task, name, docker_host=None, platform=None, inputs=None):
        self.task, self.name, self.cwd = task, name, task["project_dir"]
        self.env = {**os.environ, **({"DOCKER_HOST": docker_host} if docker_host else {})}
        self.options = (["--platform", platform] if platform else []) + (
            ["-v", f"{inputs}:{optbench.INPUTS_MOUNT}:ro"] if inputs else [])

    def docker(self, *args, **options):
        # Command output can hold binary data (build products, compressed files).
        return subprocess.run(["docker", *args], env=self.env, capture_output=True, encoding="utf-8",
                              errors="replace", **options)

    def start(self):
        self.docker("rm", "-f", self.name)
        made = self.docker("run", "-d", "--name", self.name, *self.options, "--cpus", str(self.task["cpus"]),
                           "--memory", f"{self.task['memory_mb']}m", "--network", "none",
                           "--workdir", self.cwd, self.task["image"], "sleep", "infinity")
        if made.returncode:
            raise RuntimeError(f"could not start {self.name}: {made.stderr.strip()[:400]}")
        # A pristine copy inside the container, so a worker's changes can be taken as a patch.
        self.run("rm -rf /tmp/pristine && cp -a . /tmp/pristine")
        return self

    def run(self, command, stdin=None, timeout=900):
        """(exit code, full output) of a shell command in the project directory."""
        try:
            done = self.docker("exec", "-i", self.name, "timeout", "-k", "5", str(int(timeout)), "sh", "-c", command,
                               input=stdin or "", timeout=timeout + 30)
            return done.returncode, done.stdout + done.stderr
        except subprocess.TimeoutExpired:
            return 124, f"(no response after {timeout:.0f} seconds)"

    def patch(self):
        # BusyBox diff has no -x, so .git is only excluded where diff supports it.
        return self.run(f"ln -sfn {self.cwd} /tmp/new && cd /tmp && x='' && "
                        "{ diff -x .git /dev/null /dev/null >/dev/null 2>&1 && x='-x .git -x __pycache__'; "
                        "diff -ruN $x pristine new/; }")[1]

    def export(self, destination):
        self.docker("cp", f"{self.name}:{self.cwd}", str(destination))

    def remove(self):
        self.docker("rm", "-f", self.name)


def clip(text, limit=OUTPUT_LIMIT):
    if len(text) <= limit:
        return text
    return f"{text[:limit // 2]}\n... ({len(text) - limit} characters cut) ...\n{text[-limit // 2:]}"


# ============================================================================
# AGENTS: each works in a Box until it finishes or the deadline passes.
# ============================================================================

def chat_model(provider_name, model):
    """A function from chat messages to (reply, input tokens, output tokens), for OpenAI-style servers."""
    client = lab.get_provider(provider_name).client

    def chat(messages):
        resp = client.chat.completions.create(model=model, messages=messages, max_completion_tokens=16384)
        usage = resp.usage
        return (resp.choices[0].message.content or "",
                usage.prompt_tokens if usage else 0, usage.completion_tokens if usage else 0)

    return chat


def shell_agent(chat, box, goal, deadline, log):
    """Ask the model for one shell block at a time and feed back the output. Returns its last reply."""
    minutes = (deadline - time.time()) / 60
    messages = [{"role": "system", "content": SHELL_SYSTEM.format(cwd=box.cwd, minutes=minutes)},
                {"role": "user", "content": goal}]
    usage, reply = [0, 0], ""
    while time.time() < deadline:
        try:
            reply, tokens_in, tokens_out = chat(messages)
        except Exception as exc:
            log({"error": f"{type(exc).__name__}: {exc}"})
            break
        usage = [usage[0] + tokens_in, usage[1] + tokens_out]
        blocks = re.findall(r"```(?:sh|bash|shell)?\n(.*?)```", reply, re.DOTALL)
        if not blocks:
            log({"reply": reply})
            break
        left = deadline - time.time()
        code, output = box.run(blocks[-1], timeout=max(1, min(900, left)))
        log({"reply": reply, "command": blocks[-1], "exit": code, "output": clip(output)})
        messages += [{"role": "assistant", "content": reply},
                     {"role": "user", "content": f"exit code {code}; {max(0, deadline - time.time()) / 60:.0f} "
                                                 f"minutes left\n{clip(output)}"}]
        del messages[2:-2 * KEEP_TURNS]  # the goal stays; the oldest exchanges go
    return {"summary": reply, "input_tokens": usage[0], "output_tokens": usage[1]}


def claude_code_agent(box, goal, deadline, log, model=FABLE):
    """Claude Code on this machine, allowed one tool: a `./box` script that runs commands in the container."""
    with tempfile.TemporaryDirectory() as workdir:
        script = Path(workdir) / "box"
        script.write_text(f'#!/bin/sh\nexec docker exec -i {box.name} sh -c "$1"\n')
        script.chmod(0o755)
        prompt = goal + CLAUDE_NOTE.format(cwd=box.cwd, minutes=(deadline - time.time()) / 60)
        try:
            done = subprocess.run(
                ["claude", "-p", "--model", model, "--tools", "Bash", "--allowedTools", "Bash(./box:*)",
                 "--strict-mcp-config", "--setting-sources", "", "--no-session-persistence",
                 "--output-format", "json"],
                input=prompt, capture_output=True, text=True, cwd=workdir, env=box.env,
                timeout=max(1, deadline - time.time()))
            data = json.loads(done.stdout)
            data = data[-1] if isinstance(data, list) else data
        except subprocess.TimeoutExpired:
            data = {"result": "(stopped at the deadline)"}
        except json.JSONDecodeError:
            data = {"result": f"(claude failed: {(done.stderr or done.stdout).strip()[:400]})"}
    usage = data.get("usage") or {}
    result = {"summary": data.get("result") or "", "turns": data.get("num_turns"),
              "cost_usd": data.get("total_cost_usd"),
              "input_tokens": sum(usage.get(k) or 0 for k in ("input_tokens", "cache_creation_input_tokens",
                                                               "cache_read_input_tokens")),
              "output_tokens": usage.get("output_tokens") or 0}
    log(result)
    return result


# ============================================================================
# SYSTEMS UNDER TEST
# ============================================================================

def run_single(args, task, make_box, agent, record):
    box = make_box("single").start()
    try:
        outcome = agent(box, task["instruction"].read_text(), time.time() + args.minutes * 60, record("agent"))
        box.export(record.folder / "source")
        return {"agent": outcome}
    finally:
        args.keep or box.remove()


def run_swarm(args, task, make_box, lead, worker, record):
    """The lead plans, workers each try one idea in a private container, the lead merges their patches."""
    instruction = task["instruction"].read_text()
    deadline = time.time() + args.minutes * 60
    final = make_box("lead").start()
    try:
        survey = final.run("find . -type f -not -path './.git/*' | xargs wc -c 2>/dev/null | sort -rn | head -80")[1]
        plan_call = lab.ClaudeCodeProvider().complete(
            FABLE, PLAN_SYSTEM.format(n=args.workers),
            f"{instruction}\n\n---\nLargest files in {final.cwd} (bytes):\n{clip(survey)}")
        ideas = [step["subtask"] for step in lab.parse_plan(plan_call.text, args.workers, instruction)]
        record("plan")({"raw": plan_call.text, "ideas": ideas})
        worker_deadline = time.time() + (deadline - time.time()) * args.worker_share

        def work(index):
            box = make_box(f"worker{index + 1}").start()
            try:
                goal = WORKER_GOAL.format(instruction=instruction, idea=ideas[index])
                outcome = worker(box, goal, worker_deadline, record(f"worker{index + 1}"))
                return {**outcome, "idea": ideas[index], "patch": box.patch()}
            finally:
                args.keep or box.remove()

        with ThreadPoolExecutor(max_workers=args.worker_parallel) as pool:
            workers = list(pool.map(work, range(len(ideas))))

        final.run("mkdir -p /tmp/patches")
        notes = []
        for i, w in enumerate(workers, 1):
            (record.folder / f"worker{i}.patch").write_text(w["patch"])
            final.run(f"cat > /tmp/patches/worker{i}.patch", stdin=w.pop("patch"))
            notes.append(f"[Worker {i}] Asked to try: {w['idea']}\nReported: {w['summary'] or '(nothing)'}")
        merge = lead(final, MERGE_GOAL.format(instruction=instruction, cwd=final.cwd, notes="\n\n".join(notes)),
                     deadline, record("lead"))
        final.export(record.folder / "source")
        return {"ideas": ideas, "workers": workers, "lead": merge,
                "plan_tokens": [plan_call.input_tokens, plan_call.output_tokens]}
    finally:
        args.keep or final.remove()


class Recorder:
    """One folder per run; record(name) gives a function that appends events to name.jsonl."""

    def __init__(self, folder):
        self.folder = folder
        folder.mkdir(parents=True)

    def __call__(self, name):
        def log(event):
            with (self.folder / f"{name}.jsonl").open("a") as out:
                out.write(json.dumps({"at": datetime.now().isoformat(timespec="seconds"), **event}) + "\n")
        return log


def main(argv=None, task=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("task")
    parser.add_argument("--mode", choices=["single", "swarm"], default="single")
    parser.add_argument("--agent", choices=["fable", "qwen"], default="fable", help="the single agent")
    parser.add_argument("--workers", type=int, default=4, help="swarm: ideas the lead may hand out")
    parser.add_argument("--worker-parallel", type=int, default=1,
                        help="swarm: worker containers at once (each wants the Task's 8 CPUs)")
    parser.add_argument("--worker-share", type=float, default=0.5, help="swarm: share of the time given to workers")
    parser.add_argument("--minutes", type=float, help="time budget (default: the Task's own, 120)")
    parser.add_argument("--qwen-model", default="", help="default: whatever the Qwen server reports")
    parser.add_argument("--docker-host", default=os.environ.get("DOCKER_HOST", ""), help="e.g. ssh://user@linux-box")
    parser.add_argument("--platform", default="", help="e.g. linux/amd64 to emulate on an ARM machine (slow)")
    parser.add_argument("--inputs", default="", help="folder of public inputs on the Docker host, for the "
                                                     "five Tasks whose images hold none")
    parser.add_argument("--keep", action="store_true", help="leave the containers running afterwards")
    args = parser.parse_args(argv)
    task = task or optbench.task(args.task)
    if task["id"] in optbench.NEEDS_INPUTS and not args.inputs:
        parser.error(f"{task['id']} has no input data in its image. Fetch its public inputs on the Docker host "
                     "(benchmarks/vendor/optimization-bench/docs/agent-runner.md) and pass --inputs DIR.")
    args.minutes = args.minutes or task["agent_seconds"] / 60

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    label = args.agent if args.mode == "single" else f"swarm{args.workers}"
    record = Recorder(RUNS / f"{stamp}-{task['id']}-{label}")
    make_box = lambda role: Box(task, f"optbench-{task['id']}-{stamp}-{role}", args.docker_host, args.platform,
                                args.inputs)

    def qwen(box, goal, deadline, log):
        model = args.qwen_model or lab.list_local_models("tenstorrent")[0]
        return shell_agent(chat_model("tenstorrent", model), box, goal, deadline, log)

    started = time.time()
    if args.mode == "single":
        outcome = run_single(args, task, make_box, qwen if args.agent == "qwen" else claude_code_agent, record)
    else:
        outcome = run_swarm(args, task, make_box, claude_code_agent, qwen, record)
    summary = {"task": task["id"], "mode": args.mode, "label": label, "minutes_allowed": args.minutes,
               "minutes_used": round((time.time() - started) / 60, 1), "image": task["image"],
               "docker_host": args.docker_host or "local", "official_budget": args.minutes * 60 == task["agent_seconds"],
               **outcome}
    (record.folder / "run.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(f"\nSaved to {record.folder}\n  source/   the submission (the project directory at the deadline)\n"
          f"  run.json  what ran, tokens and summaries\nScore it on the scoring machine: "
          f"python scripts/optbench.py plan {task['id']}   (step 2, with --source {record.folder / 'source'})")
    return record.folder


if __name__ == "__main__":
    main()
