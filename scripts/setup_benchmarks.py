"""Download pinned benchmark sources and prepare reproducible, disjoint pilot/holdout sets.

No inference or paid API calls. Run with --download on a fresh checkout.
"""
import argparse
import hashlib
import importlib.util
import json
import os
import random
import subprocess
import sys
import tarfile
import zipfile
from collections import Counter, defaultdict

from swarm_lab.config import QUESTIONS_DIR, ROOT

BASE = ROOT / "benchmarks"
RAW = BASE / "data" / "raw"
VENDOR = BASE / "vendor"
REPOS = {
    "longbench": ("THUDM/LongBench", "2e00731f8d0bff23dc4325161044d0ed8af94c1e"),
    "musique": ("StonyBrookNLP/musique", "922ac98f19a201998dbdae6d7f2887a5258dbdeb"),
    "ruler": ("NVIDIA/RULER", "db43f92ff634bbce1c33d1fb15858aec4bba509a"),
    "livebench": ("LiveBench/LiveBench", "1d1006a0d10ece52c2e706f8a208a659b5bbb96f"),
}
DATA_URLS = {
    "longbench-v2.json": "https://huggingface.co/datasets/THUDM/LongBench-v2/resolve/main/data.json",
    "livebench-reasoning.parquet": "https://huggingface.co/datasets/livebench/reasoning/resolve/main/data/test-00000-of-00001.parquet",
}
DATA_HASHES = {
    "musique-ans-dev.jsonl": "15fa63794d18a94ce12411aca6e2327e65b6e83b0b1490efab3f1962e48abf3b",
    "longbench-v2.json": "15d61c22d92c96900b3c4948b6aeea218d3214b676a65df48e7b8555604c7fe2",
    "livebench-reasoning.parquet": "4204bb94c812690ef8ba5f4c1f10b5b1082ca0b7bc532166834f798aa56e2a3c",
}


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def download(url, path):
    if path.exists():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(path.suffix + ".partial")
    subprocess.run(["curl", "-fLsS", "--retry", "2", "--max-time", "600", url, "-o", str(partial)], check=True)
    partial.replace(path)


def bootstrap():
    for name, (repo, revision) in REPOS.items():
        target = VENDOR / name
        if target.exists():
            continue
        archive = RAW / f"{name}-{revision}.tar.gz"
        download(f"https://api.github.com/repos/{repo}/tarball/{revision}", archive)
        with tarfile.open(archive) as tar:
            for member in tar.getmembers():
                parts = member.name.split("/", 1)
                if len(parts) == 2 and parts[1]:
                    member.name = parts[1]
                    tar.extract(member, target, filter="data")
    words = VENDOR / "ruler/scripts/data/synthetic/json/english_words.json"
    if not words.exists() or words.read_bytes().startswith(b"version https://git-lfs.github.com/spec/"):
        downloaded = RAW / "english_words.json"
        download(f"https://media.githubusercontent.com/media/NVIDIA/RULER/{REPOS['ruler'][1]}/scripts/data/synthetic/json/english_words.json", downloaded)
        words.write_bytes(downloaded.read_bytes())
    for name, url in DATA_URLS.items():
        download(url, RAW / name)
    musique = RAW / "musique-ans-dev.jsonl"
    if not musique.exists():
        archive = RAW / "musique_v1.0.zip"
        download("https://drive.usercontent.google.com/download?id=1tGdADlNjWFaHLeZZGShh2IRcpO6Lv24h&export=download&confirm=t", archive)
        with zipfile.ZipFile(archive) as z:
            musique.write_bytes(z.read("data/musique_ans_v1.0_dev.jsonl"))


def read_jsonl(path):
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def chunks(text, words):
    # Slice at whitespace boundaries without dropping or rewriting source characters.
    import re
    boundaries = [m.end() for m in re.finditer(r"\S+\s*", text)]
    ends = boundaries[words-1::words]
    if not ends or ends[-1] != len(text):
        ends.append(len(text))
    docs, start = [], 0
    for end in ends:
        if end > start:
            docs.append({"id": f"D{len(docs)+1}", "title": f"Source chunk {len(docs)+1}", "text": text[start:end]})
            start = end
    assert "".join(d["text"] for d in docs) == text
    return docs


def base_question(benchmark, source_id, task_text, answers, scorer, family, **extra):
    return {"id": f"{benchmark}-{source_id}", "type": "cross-doc", "task": task_text,
            "expected": answers, "family": f"{benchmark}/{family}", "tier": "hard", "core": True,
            "evaluation": {"scorer": scorer, "answers": answers, "benchmark": benchmark,
                           "source_id": str(source_id), **extra}}


def select(rows, count, seed, key):
    """Deterministic round-robin sampling across families, independent of outcomes."""
    rng = random.Random(seed)
    groups = defaultdict(list)
    for row in rows:
        groups[key(row)].append(row)
    for group in groups.values():
        rng.shuffle(group)
    selected = []
    while len(selected) < count:
        progressed = False
        for name in sorted(groups):
            if groups[name] and len(selected) < count:
                selected.append(groups[name].pop())
                progressed = True
        if not progressed:
            raise ValueError(f"Requested {count} questions, but only {len(selected)} qualify")
    return selected


def longbench(args):
    source = json.loads((RAW / "longbench-v2.json").read_text())
    # Conservative byte bound: a byte-level tokenizer needs no more tokens than
    # UTF-8 bytes. Leave ample space for wrappers/output; never silently truncate.
    eligible = [r for r in source if len(r["context"].encode()) + len(r["question"].encode())
                + sum(len(r[f"choice_{c}"].encode()) for c in "ABCD") <= args.max_input_bytes]
    rows = select(eligible, 2 * args.count, args.seed, lambda r: r["domain"])
    template = (VENDOR / "longbench/prompts/0shot.txt").read_text()
    out = []
    for r in rows:
        task = "What is the correct answer to this question: " + r["question"] + "\nChoices:\n"
        task += "\n".join(f"({c}) {r[f'choice_{c}']}" for c in "ABCD")
        task += '\nFormat your response as: "The correct answer is (A)" (replace A with your choice).'
        q = base_question("longbench_v2", r["_id"], task, [r["answer"]], "longbench_v2", r["domain"],
                          source_length=r["length"], source_difficulty=r["difficulty"])
        q["tier"] = r["difficulty"]
        q["documents"] = chunks(r["context"], args.chunk_words)
        prompt = template.replace("$DOC$", r["context"].strip()).replace("$Q$", r["question"].strip())
        for c in "ABCD":
            prompt = prompt.replace(f"$C_{c}$", r[f"choice_{c}"].strip())
        q["single_prompt"] = prompt
        q["size"] = len(q["documents"])
        out.append(q)
    return out


def musique(args):
    rows = select(read_jsonl(RAW / "musique-ans-dev.jsonl"), 2 * args.count, args.seed, lambda r: r["id"][0])
    out = []
    for r in rows:
        assert r["answerable"]
        q = base_question("musique", r["id"], r["question"] +
                          "\nEnd with one line: Final answer: <short answer only>",
                          list(dict.fromkeys([r["answer"]] + r["answer_aliases"])),
                          "musique_answer", r["id"].split("__")[0], split="dev", metrics="answer_em, answer_f1")
        q["documents"] = [{"id": f"D{p['idx']}", "title": p["title"], "text": p["paragraph_text"]}
                          for p in r["paragraphs"]]
        q["size"] = len(q["documents"])
        out.append(q)
    return out


def livebench(args):
    import pyarrow.parquet as pq
    rows = pq.read_table(RAW / "livebench-reasoning.parquet").to_pylist()
    for r in rows:
        for key in ("livebench_release_date", "livebench_removal_date"):
            if hasattr(r[key], "strftime"):
                r[key] = r[key].strftime("%Y-%m-%d")
    rows = [r for r in rows if r["livebench_release_date"] <= args.livebench_release and
            (not r["livebench_removal_date"] or r["livebench_removal_date"] > args.livebench_release)
            and r["task"] in {"spatial", "web_of_lies_v2", "zebra_puzzle"}]
    rows = select(rows, 2 * args.count, args.seed, lambda r: r["task"])
    out = []
    for r in rows:
        if len(r["turns"]) != 1:
            raise ValueError("Only single-turn LiveBench tasks are supported in this pilot")
        q = base_question("livebench", r["question_id"], r["turns"][0], [r["ground_truth"]],
                          "livebench_reasoning", r["task"], release_date=r["livebench_release_date"],
                          task=r["task"])
        q["type"] = "sequential"
        out.append(q)
    return out


def ruler(args):
    import yaml
    constants_path = VENDOR / "ruler/scripts/data/synthetic/constants.py"
    spec = importlib.util.spec_from_file_location("ruler_generation_constants", constants_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    config = yaml.safe_load((VENDOR / "ruler/scripts/synthetic.yaml").read_text())
    out = []
    # Official generator and configurations; cl100k length bands are a fixed
    # experimental control, not a claim about Qwen's tokenizer or leaderboard.
    for task in ("vt", "cwe", "fwe"):
        conf = config[task]
        base = module.TASKS[conf["task"]]
        for length in args.ruler_lengths:
            folder = BASE / "data" / f"ruler-{args.seed}-{length}"
            count = max(2, (2 * args.count + 3 * len(args.ruler_lengths) - 1) // (3 * len(args.ruler_lengths)))
            cmd = [sys.executable, str(VENDOR / f"ruler/scripts/data/synthetic/{conf['task']}.py"),
                   "--save_dir", str(folder), "--save_name", task, "--tokenizer_type", "openai",
                   "--tokenizer_path", "cl100k_base", "--max_seq_length", str(length),
                   "--tokens_to_generate", str(base["tokens_to_generate"]), "--num_samples", str(count),
                   "--random_seed", str(args.seed), "--template", base["template"] + base["answer_prefix"]]
            for k, v in conf["args"].items():
                cmd += [f"--{k}", str(v)]
            env = dict(os.environ, TIKTOKEN_CACHE_DIR=str(BASE / "cache" / "tiktoken"))
            log = BASE / f"ruler-{task}-{length}.log"
            with log.open("w") as stream:
                result = subprocess.run(cmd, env=env, stdout=stream, stderr=subprocess.STDOUT)
            if result.returncode:
                raise RuntimeError(f"RULER generation failed; see {log}")
            rows = read_jsonl(folder / task / "validation.jsonl")
            for r in rows:
                prompt = r["input"]
                # These selected official templates have fixed text around context.
                prefix, suffix = base["template"].split("{context}")
                suffix_start = suffix.split("{query}")[0]
                start = prompt.rfind(prefix) + len(prefix)
                end = prompt.rfind(suffix_start) if suffix_start else len(prompt)
                if not prompt.startswith(prefix) or end < start:
                    raise ValueError(f"Cannot split official RULER prompt for {task}")
                context = prompt[start:end]
                task_text = prompt[:start] + "[Read the supplied source chunks.]" + prompt[end:] + r.get("answer_prefix", "")
                q = base_question("ruler", f"{task}-{length}-{args.seed}-{r['index']}", task_text,
                                  r["outputs"], "ruler_all", f"{task}/{length}",
                                  tokenizer="cl100k_base", length_band=length, seed=args.seed)
                q["single_prompt"] = prompt + r.get("answer_prefix", "")
                q["documents"] = chunks(context, args.chunk_words)
                q["size"] = len(q["documents"])
                q["type"] = "cross-doc" if task == "vt" else "fan-in"
                out.append(q)
    return select(out, 2 * args.count, args.seed, lambda q: q["family"])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--download", action="store_true")
    p.add_argument("--benchmarks", nargs="+", choices=["longbench", "musique", "ruler", "livebench"],
                   default=["longbench", "musique", "ruler", "livebench"])
    p.add_argument("--count", type=int, default=30, help="questions per benchmark in EACH of pilot and holdout")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--chunk-words", type=int, default=1500)
    p.add_argument("--max-input-bytes", type=int, default=100000)
    p.add_argument("--ruler-lengths", nargs="+", type=int, default=[4096, 16384, 32768])
    p.add_argument("--livebench-release", default="2024-11-25", help="public snapshot release")
    args = p.parse_args()
    if args.count < 1 or args.chunk_words < 1 or args.max_input_bytes < 1 or min(args.ruler_lengths) < 4096:
        p.error("Counts and sizes must be positive; RULER lengths must be at least 4096")
    RAW.mkdir(parents=True, exist_ok=True)
    if args.download:
        bootstrap()
    for name, expected_hash in DATA_HASHES.items():
        if (RAW / name).exists() and digest(RAW / name) != expected_hash:
            raise ValueError(f"Dataset snapshot changed: {name}. Review before updating its pinned hash.")
    import swarm_lab as lab
    for name in args.benchmarks:
        print(f"Preparing {name}...", flush=True)
        questions = globals()[name](args)
        for split, selected in (("pilot", questions[:args.count]), ("holdout", questions[args.count:])):
            path = QUESTIONS_DIR / f"questions_benchmark_{name}_{split}.jsonl"
            for q in selected:
                q["evaluation"]["study_split"] = split
            lab.save_questions(selected, path)
            manifest = {"benchmark": name, "study_split": split, "options": vars(args),
                        "source_revisions": {n: {"repo": r, "commit": s} for n, (r, s) in REPOS.items()},
                        "raw_sha256": {p.name: digest(p) for p in RAW.iterdir() if p.is_file() and p.suffix in {".json", ".jsonl", ".parquet"}},
                        "question_sha256": digest(path), "ids": [q["id"] for q in selected],
                        "families": dict(Counter(q["family"] for q in selected)),
                        "protocol": "Swarm Lab adaptation; not an official leaderboard submission"}
            (BASE / f"{name}_{split}.manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
            print(f"  {path.name}: {len(selected)} questions", flush=True)


if __name__ == "__main__":
    main()
