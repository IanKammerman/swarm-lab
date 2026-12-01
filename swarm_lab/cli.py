"""Command line: python -m swarm_lab {run,report,list,regrade}."""

import argparse
import json
import sys
from dataclasses import asdict

from . import storage
from .analysis import GROUPINGS, format_summary
from .config import DEFAULT_MODELS, LOCAL_MAX_OUTPUT_TOKENS, QUESTION_TYPES, QUESTIONS_PATH, TIERS
from .experiment import ExperimentConfig, estimate_llm_calls, run_experiment
from .grading import grade_answer
from .questions import load_questions
from .storage import connect, list_experiments, load_runs


def cli_progress(event):
    if event["type"] == "experiment_start":
        cli_progress.total, cli_progress.done = event["total"], 0
        print(f"Experiment {event['experiment_id']}: {event['total']} runs")
    elif event["type"] == "run_done":
        row = event["row"]
        cli_progress.done += 1
        status = "ok " if row["correct"] else "MISS"
        error = f"  ERROR: {row['error']}" if row["error"] else ""
        print(f"[{cli_progress.done}/{cli_progress.total}] {status} {row['question_id']:<6} "
              f"{row['config']:<12} trial {row['trial']}  score {row['score']:.2f}  "
              f"{row['input_tokens'] + row['output_tokens']} tok  {row['seconds']:.1f}s{error}")


def build_parser():
    parser = argparse.ArgumentParser(description="Single agent vs. LLM swarm experiments.")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="run an experiment")
    run.add_argument("--provider", choices=sorted(DEFAULT_MODELS), default="mock")
    for role in ("lead", "worker", "single"):
        run.add_argument(f"--{role}-provider", choices=sorted(DEFAULT_MODELS), default="",
                         help=f"provider for the {role} only (default: --provider)")
    run.add_argument("--lead-model", default="")
    run.add_argument("--worker-model", default="")
    run.add_argument("--single-model", default="")
    run.add_argument("--sizes", type=int, nargs="*", default=[2, 4, 8], help="swarm sizes to test")
    run.add_argument("--trials", type=int, default=1)
    run.add_argument("--no-single", action="store_true", help="skip the single-agent baseline")
    run.add_argument("--questions", default=str(QUESTIONS_PATH))
    run.add_argument("--ids", nargs="*", help="only these question ids")
    run.add_argument("--type", choices=QUESTION_TYPES, help="only this question type")
    run.add_argument("--family", nargs="*", help="only these question families")
    run.add_argument("--tier", choices=TIERS, help="only this difficulty tier")
    run.add_argument("--core", action="store_true", help="only the questions marked core (a cheaper subset)")
    run.add_argument("--name", default="", help="label added to the experiment id")
    run.add_argument("--resume", default="", metavar="EXPERIMENT_ID",
                     help="continue an interrupted experiment, skipping runs it already has "
                          "(pass the same options as the original run)")
    run.add_argument("--parallel-runs", type=int, default=1,
                     help="runs to execute at once (faster; per-run timings share the hardware)")
    run.add_argument("--second-round", action="store_true",
                     help="let the lead send follow-up subtasks after the first worker reports")
    run.add_argument("--structured-reports", action="store_true",
                     help="workers reply with JSON facts carrying a quote and a confidence")
    run.add_argument("--worker-parallel", type=int, default=16,
                     help="worker calls in flight at once inside one swarm")
    run.add_argument("--local-max-tokens", type=int, default=LOCAL_MAX_OUTPUT_TOKENS,
                     help="output budget per local-model call, including reasoning tokens")
    run.add_argument("--worker-thinking", action="store_true",
                     help="let Tenstorrent workers reason before answering (slower; off by default)")

    report = sub.add_parser("report", help="summarize saved runs")
    report.add_argument("--experiment", nargs="*", help="experiment ids (default: latest)")
    report.add_argument("--all", action="store_true", help="include every experiment")
    report.add_argument("--by", choices=sorted(GROUPINGS) + ["none"], default="type",
                        help="break results down by question type, family or tier")

    sub.add_parser("list", help="list saved experiments")
    sub.add_parser("regrade", help="re-score every saved run with the current grading rules")
    return parser


def select_questions(args):
    questions = load_questions(args.questions)
    if args.ids:
        questions = [q for q in questions if q["id"] in args.ids]
    if args.type:
        questions = [q for q in questions if q["type"] == args.type]
    if args.family:
        questions = [q for q in questions if q.get("family") in args.family]
    if args.tier:
        questions = [q for q in questions if q.get("tier") == args.tier]
    if args.core:
        questions = [q for q in questions if q.get("core")]
    if not questions:
        sys.exit("No questions selected.")
    return questions


def run_command(args):
    questions = select_questions(args)
    cfg = ExperimentConfig(
        provider=args.provider, lead_model=args.lead_model, worker_model=args.worker_model,
        single_model=args.single_model, lead_provider=args.lead_provider,
        worker_provider=args.worker_provider, single_provider=args.single_provider,
        swarm_sizes=args.sizes, trials=args.trials,
        include_single=not args.no_single, name=args.name, parallel_runs=args.parallel_runs,
        resume=args.resume, second_round=args.second_round, worker_parallel=args.worker_parallel,
        structured_reports=args.structured_reports,
        local_max_output_tokens=args.local_max_tokens, worker_thinking=args.worker_thinking)
    print(f"Config: {asdict(cfg)}")
    print(f"Up to {estimate_llm_calls(cfg, len(questions))} LLM calls")
    try:
        experiment_id = run_experiment(cfg, questions, on_event=cli_progress)
    except Exception as exc:  # e.g. missing API key or SDK not installed
        sys.exit(f"Could not start: {type(exc).__name__}: {exc}")
    print("\n" + format_summary(load_runs([experiment_id])))
    print(f"\nSaved to {storage.DB_PATH}")


def report_command(args):
    experiments = list_experiments()
    if not experiments:
        sys.exit("No runs saved yet.")
    ids = None if args.all else (args.experiment or [experiments[0]["experiment_id"]])
    print(f"Experiments: {'all' if ids is None else ', '.join(ids)}")
    print(format_summary(load_runs(ids), None if args.by == "none" else args.by))


def regrade_command(args):
    changed = 0
    with connect() as conn:
        for row in load_runs():
            g = grade_answer(row["answer"], row["expected"], (row["trace"] or {}).get("evaluation"))
            changed += g["correct"] != row["correct"]
            trace = row["trace"] or {}
            if trace.get("evaluation"):
                trace["grading"] = g
            conn.execute("UPDATE runs SET score=?, correct=?, found=?, missed=?, trace=? WHERE id=?",
                         (g["score"], int(g["correct"]), json.dumps(g["found"]), json.dumps(g["missed"]),
                          json.dumps(trace), row["id"]))
    print(f"Regraded all runs; {changed} changed between correct and incorrect.")


def list_command(args):
    for e in list_experiments():
        print(f"{e['experiment_id']:<44} {e['started']}  {e['provider']:<10} {e['runs']} runs")


COMMANDS = {"run": run_command, "report": report_command, "regrade": regrade_command, "list": list_command}


def main(argv=None):
    args = build_parser().parse_args(argv)
    COMMANDS[args.command](args)
