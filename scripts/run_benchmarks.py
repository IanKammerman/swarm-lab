"""Preview or run public benchmark comparisons using existing Swarm Lab providers."""
import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

import swarm_lab as lab


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--benchmark", choices=["longbench", "musique", "ruler", "livebench"], default="longbench")
    p.add_argument("--split", choices=["pilot", "holdout"], default="pilot")
    p.add_argument("--limit", type=int, default=5, help="0 means the entire prepared split")
    p.add_argument("--sizes", nargs="+", type=int, default=[4])
    p.add_argument("--trials", type=int, default=1)
    p.add_argument("--mode", choices=["all", "qwen", "fable", "mixed"], default="all")
    p.add_argument("--second-round", action="store_true")
    p.add_argument("--structured-reports", action="store_true", help="workers reply with JSON facts")
    p.add_argument("--worker-parallel", type=int, default=16)
    p.add_argument("--local-max-tokens", type=int, default=16384)
    p.add_argument("--worker-thinking", action="store_true", help="let Qwen workers reason before answering")
    p.add_argument("--qwen-model", default="Qwen/Qwen3.8-27B")
    p.add_argument("--fable-model", default="claude-fable-5-2")
    p.add_argument("--execute", action="store_true", help="make real model calls; otherwise only print the plan")
    p.add_argument("--mock", action="store_true", help="execute with fake models and an isolated database")
    p.add_argument("--db", type=Path, help="override results database")
    args = p.parse_args()
    if args.limit < 0 or args.trials < 1 or args.worker_parallel < 1 or args.local_max_tokens < 1 or any(n < 1 or n > 128 for n in args.sizes):
        p.error("limit must be nonnegative, trials/workers positive, sizes between 1 and 128")
    path = lab.QUESTIONS_DIR / f"questions_benchmark_{args.benchmark}_{args.split}.jsonl"
    questions = lab.load_questions(path)
    if not questions:
        p.error(f"Prepare the questions first: python scripts/setup_benchmarks.py --download --benchmarks {args.benchmark}")
    manifest_path = lab.ROOT / "benchmarks" / f"{args.benchmark}_{args.split}.manifest.json"
    from setup_benchmarks import digest
    manifest = json.loads(manifest_path.read_text())
    if manifest["question_sha256"] != digest(path):
        p.error("Question snapshot differs from its manifest. Regenerate it before running.")
    if args.limit:
        questions = questions[:args.limit]
    configs = []
    common = {"trials": args.trials, "worker_parallel": args.worker_parallel, "second_round": args.second_round,
              "structured_reports": args.structured_reports,
              "local_max_output_tokens": args.local_max_tokens, "worker_thinking": args.worker_thinking}
    if args.mode in {"all", "qwen"}:
        configs.append(lab.ExperimentConfig(provider="tenstorrent", single_model=args.qwen_model,
                       swarm_sizes=[], name=f"bench-{args.benchmark}-{args.split}-qwen", **common))
    if args.mode in {"all", "mixed", "fable"}:
        configs.append(lab.ExperimentConfig(provider="tenstorrent", lead_provider="claude-code",
                       single_provider="claude-code", lead_model=args.fable_model, single_model=args.fable_model,
                       worker_model=args.qwen_model, swarm_sizes=[] if args.mode == "fable" else args.sizes,
                       name=f"bench-{args.benchmark}-{args.split}-fable", **common))
    if args.mock:
        for cfg in configs:
            cfg.provider = cfg.lead_provider = cfg.worker_provider = cfg.single_provider = "mock"
            cfg.name += "-mock"
    db = args.db or (lab.ROOT / "benchmarks" / "mock-results.db" if args.mock else lab.DB_PATH)
    print(f"{args.benchmark} / {args.split}: {len(questions)} questions; {args.trials} trial(s)")
    print(f"Qwen endpoint: {lab.TENSTORRENT_URL}; database: {db}")
    for cfg in configs:
        print(json.dumps(asdict(cfg), indent=2))
    print(f"Maximum calls: {sum(lab.estimate_llm_calls(c, len(questions)) for c in configs)}")
    print("Official task scorers; adapted Swarm Lab protocol. Local hardware cost is not included in $ totals.")
    if not args.execute and not args.mock:
        print("Plan only. Add --execute to run, or --mock for an offline integration check.")
        return
    if not args.mock and args.mode != "fable":
        available = lab.list_local_models("tenstorrent")
        if args.qwen_model not in available:
            sys.exit(f"Requested {args.qwen_model}; server offers: {available}")
    for cfg in configs:
        experiment = lab.run_experiment(cfg, questions, on_event=lab.cli_progress, db_path=db)
        print(lab.format_summary(lab.load_runs([experiment], db), by="family"))
        print(f"Saved experiment: {experiment}")


if __name__ == "__main__":
    main()
