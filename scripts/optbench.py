"""OptimizationBench (replit/optimization-bench), pinned: fetch it, list its Tasks, plan a run.

    python scripts/optbench.py fetch            # download the pinned release: instructions, task metadata, docs
    python scripts/optbench.py list             # the fourteen Tasks with their images and budgets
    python scripts/optbench.py show TASK        # the instruction an agent receives
    python scripts/optbench.py preflight        # can this machine run an agent container?
    python scripts/optbench.py plan TASK        # the container and scoring commands for one Task

These are two-hour agent tasks in Docker, not question files: nothing here calls a model.
optbench_agent.py runs an agent or a swarm on a Task.
"""

import argparse
import json
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tomllib

from setup_benchmarks import RAW, VENDOR, digest, download

REPO = "replit/optimization-bench"
TAG = "optimbench-v1.0.0"
COMMIT = "c119e10b36b824a244ee01aa879b99ebfccf5bc8"
TARGET = VENDOR / "optimization-bench"
# These images hold no input data; the public inputs are mounted at INPUTS_MOUNT.
NEEDS_INPUTS = ("jq-strip-openapi-descriptions", "serde-json-production-crate-index-ingestion", "sqlfmt-cli",
                "sqlglot-mozilla-transpile", "terser-minify")
INPUTS_MOUNT = "/app/workload/inputs/files"
# Enough to read every Task and follow the official procedure. Verifiers, inputs and the
# judge stay upstream: an agent must never see them, and scoring needs a full clone anyway.
KEEP = re.compile(r"^(LICENSE|NOTICE|README\.md|CITATION\.cff|docs/.+\.md|datasets/v1\.0\.json|"
                  r"tools/agent_runner/.+|tasks/[^/]+/(instruction\.md|README\.md|task\.toml|release\.json))$")


def fetch():
    archive = RAW / f"optimization-bench-{COMMIT}.tar.gz"
    download(f"https://api.github.com/repos/{REPO}/tarball/{COMMIT}", archive)
    if TARGET.exists():
        shutil.rmtree(TARGET)
    with tarfile.open(archive) as tar:
        for member in tar:
            path = member.name.split("/", 1)[-1]
            if member.isfile() and KEEP.match(path):
                member.name = path
                tar.extract(member, TARGET, filter="data")
    manifest = {"repo": REPO, "tag": TAG, "commit": COMMIT, "archive_sha256": digest(archive),
                "tasks": [t["id"] for t in tasks()]}
    (TARGET.parent.parent / "optimization-bench.manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"Fetched {REPO} at {TAG} ({COMMIT[:12]}): {len(manifest['tasks'])} Tasks in {TARGET}")


def tasks():
    """The release's Tasks, read from their own task.toml files."""
    selection = TARGET / "datasets" / "v1.0.json"
    if not selection.exists():
        sys.exit("OptimizationBench is not fetched yet. Run: python scripts/optbench.py fetch")
    found = []
    for task_id in json.loads(selection.read_text())["tasks"]:
        text = (TARGET / "tasks" / task_id / "task.toml").read_text()
        spec = tomllib.loads(text)
        meta = spec["metadata"]["optimbench"]
        # Upstream ships the digest-pinned image as a commented default.
        image = re.search(r'^#\s*docker_image\s*=\s*"([^"]+)"', text, re.MULTILINE)
        found.append({
            "id": task_id, "library": meta["library"], "language": meta["language"],
            "image": image.group(1) if image else None,
            "cpus": spec["environment"]["cpus"], "memory_mb": spec["environment"]["memory_mb"],
            "agent_seconds": int(spec["agent"]["timeout_sec"]),
            "project_dir": "/".join(spec["artifacts"][0]["source"].split("/")[:3]),
            "instruction": TARGET / "tasks" / task_id / "instruction.md",
        })
    return found


def task(task_id):
    by_id = {t["id"]: t for t in tasks()}
    if task_id not in by_id:
        sys.exit(f"Unknown Task {task_id!r}. Choose from: {', '.join(by_id)}")
    return by_id[task_id]


def host_problems():
    """Why this machine cannot run an agent container as the benchmark requires (empty if it can)."""
    problems = []
    if platform.system() != "Linux" or platform.machine() not in ("x86_64", "AMD64"):
        problems.append(f"needs Linux x86-64; this is {platform.system()} {platform.machine()}")
    info = subprocess.run(["docker", "info", "--format", "{{.NCPU}} {{.MemTotal}}"],
                          capture_output=True, text=True) if shutil.which("docker") else None
    if info is None or info.returncode:
        problems.append("the Docker daemon is not reachable")
    else:
        cpus, memory = (int(n) for n in info.stdout.split())
        if cpus < 8:
            problems.append(f"needs 8 CPUs for the container; Docker has {cpus}")
        if memory < 16 * 2**30:
            problems.append(f"needs 16 GiB for the container; Docker has {memory / 2**30:.1f} GiB")
    return problems


def plan(t):
    hours = t["agent_seconds"] / 3600
    print(f"""# {t['id']}: {t['library']} ({t['language']}), {hours:g} h agent budget

# 1. Agent machine (Linux x86-64). Give the agent only the instruction; mount nothing from the benchmark.
docker pull {t['image']}
docker run -d --name optbench-{t['id']} --cpus {t['cpus']} --memory {t['memory_mb']}m --network none \\
    {t['image']} sleep infinity
#    instruction: {t['instruction']}
#    drive the agent through `docker exec`; stop the container after {t['agent_seconds']} seconds:
docker stop optbench-{t['id']}
docker cp optbench-{t['id']}:{t['project_dir']} ./agent-source

# 2. Scoring machine, from a full clone of {REPO} at {TAG}
#    (a different machine; only Google Cloud c4-standard-32 gives a claimable score).
#    Export and score as in {TARGET / 'README.md'}, section "Scoring":
python3 -m tools.export_candidate_source --task {t['id']} --source ./agent-source \\
    --pristine ./trusted-pristine --out ./candidate-export
python3 -m judge.score --task {t['id']} --artifacts ./candidate-export/submission.json \\
    --mode provisional --separate-sandbox --stop-on-gate --cpuset 0-7 \\
    --image {t['image']} --session-control ./control/result.json --out ./result""")
    if t["id"] in NEEDS_INPUTS:
        print(f"\n# This image holds no input data: mount the public inputs read-only at {INPUTS_MOUNT}\n"
              f"# (see {TARGET / 'docs' / 'agent-runner.md'}).")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("fetch")
    sub.add_parser("list")
    sub.add_parser("preflight")
    for name in ("show", "plan"):
        sub.add_parser(name).add_argument("task")
    args = parser.parse_args()
    if args.command == "fetch":
        fetch()
    elif args.command == "list":
        print(f"{'task':<45} {'project':<34} {'language':<17} {'cpus':>4} {'GiB':>4} {'hours':>5}  image pinned")
        for t in tasks():
            print(f"{t['id']:<45} {t['library']:<34} {t['language']:<17} {t['cpus']:>4} "
                  f"{t['memory_mb'] // 1024:>4} {t['agent_seconds'] / 3600:>5g}  {'yes' if '@sha256:' in (t['image'] or '') else 'NO'}")
    elif args.command == "show":
        print(task(args.task)["instruction"].read_text())
    elif args.command == "preflight":
        problems = host_problems()
        for problem in problems:
            print(f"FAIL: {problem}")
        print("This machine cannot run OptimizationBench agent containers." if problems
              else "ok: this machine can run an agent container (scoring still needs the reference machine).")
        sys.exit(1 if problems else 0)
    else:
        plan(task(args.task))


if __name__ == "__main__":
    main()
