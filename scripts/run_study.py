"""The v3 study in one command, most important experiments first.

    python scripts/run_study.py              # print the plan with a time and cost estimate, then run it
    python scripts/run_study.py --dry-run    # print the plan only
    python scripts/run_study.py --mock       # rehearse offline with the mock provider
    python scripts/run_study.py --phases 1 2 # only these phases

Safe to interrupt: run it again and it continues where it stopped. If the Qwen server or the
Claude login stops answering, it halts and sets the affected runs aside so they are redone.
"""

import argparse
import math
import sys
import threading

import swarm_lab as lab

QUESTIONS = lab.QUESTIONS_PATH
FABLE = "claude-fable-5-2"
QWEN = "Qwen/Qwen3.8-27B"  # replaced by whatever the server reports when it is reachable
SWARM_SIZES = [16, 4, 64, 128]  # in priority order
QWEN_BATCH = 16  # requests the QuietBox serves at once
QWEN_TOKENS_PER_SECOND = 8
QWEN_MAX_OUTPUT_TOKENS = 16384
STUDY = "v3-study-16k"  # v3-study and v3-study-qwen ran Qwen at a 4,096-token cap
OUTAGE = ("APIConnectionError", "APITimeoutError", "InternalServerError", "RuntimeError", "run crashed")


def build_phases(questions):
    """Each phase is one experiment config over some questions. Core questions (copy a) come first;
    the second round goes to the cross-document families first, where it should matter most."""
    phases = []

    def swarms(pool, tag, second_round=False, note=""):
        for size in SWARM_SIZES:
            # A bigger swarm only differs from the next smaller one when there are more documents than that.
            smaller = max([s for s in SWARM_SIZES if s < size], default=0)
            phases.append({"name": f"Fable lead + Qwen workers, swarm-{size}{note} ({tag})", "system": "swarm",
                           "size": size, "second_round": second_round,
                           "questions": [q for q in pool if q["size"] > smaller]})

    for core in (True, False):
        pool = [q for q in questions if bool(q.get("core")) == core]
        tag = "core" if core else "rest"
        phases.append({"name": f"Fable alone ({tag})", "system": "fable", "questions": pool})
        phases.append({"name": f"Qwen alone ({tag})", "system": "qwen", "questions": pool})
        swarms(pool, tag)
        swarms([q for q in pool if q["type"] == "cross-doc"], tag, True, " + round 2, cross-doc")
        swarms([q for q in pool if q["type"] != "cross-doc"], tag, True, " + round 2, other")
    return phases


def phase_config(phase, mock, worker_model, trials):
    """(experiment id, ExperimentConfig) for a phase. Qwen alone gets its own experiment so its
    single-agent rows do not collide with Fable's."""
    prefix = "mock-" if mock else ""
    hosted = "mock" if mock else "claude-code"
    local = "mock" if mock else "tenstorrent"
    models = {} if mock else {"lead_model": FABLE, "single_model": FABLE, "worker_model": worker_model}
    if phase["system"] == "fable":
        return lab.ExperimentConfig(provider=hosted, swarm_sizes=[], trials=trials, resume=prefix + STUDY, **models)
    if phase["system"] == "qwen":
        models = {} if mock else {"single_model": worker_model}
        return lab.ExperimentConfig(provider=local, swarm_sizes=[], trials=trials, parallel_runs=8,
                                    local_max_output_tokens=QWEN_MAX_OUTPUT_TOKENS, resume=prefix + STUDY + "-qwen", **models)
    size = phase["size"]
    return lab.ExperimentConfig(
        provider=local, lead_provider=hosted, single_provider=hosted, swarm_sizes=[size], include_single=False,
        trials=trials, second_round=phase["second_round"], worker_parallel=QWEN_BATCH,
        parallel_runs=max(1, QWEN_BATCH // size), local_max_output_tokens=QWEN_MAX_OUTPUT_TOKENS,
        resume=prefix + STUDY, **models)


def measured_fable_alone():
    """(seconds, dollars) Fable alone already took per (family, size), from the saved study runs."""
    with lab.connect() as conn:
        return {(r[0], r[1]): (r[2], r[3]) for r in conn.execute(
            "SELECT question_family, question_size, AVG(seconds), AVG(cost_usd) FROM runs "
            "WHERE experiment_id = ? AND config = 'single' AND error = '' GROUP BY 1, 2", (STUDY,))}


def estimate(phase, q, measured):
    """Rough (seconds, Fable dollars) for one run. Tuned on the 18-19 November runs; treat as +-50%."""
    documents, answers = q["size"], len(q["expected"])
    words = sum(len(d["text"].split()) for d in q["documents"])
    task_tokens = 2.2 * words
    answer_tokens = 300 + 40 * answers
    price_in, price_out = lab.PRICES[FABLE]
    if phase["system"] == "fable":
        return measured.get((q["family"], q["size"])) or (
            5 + answer_tokens / 60, (task_tokens * price_in + answer_tokens * price_out) / 1e6)
    if phase["system"] == "qwen":
        return 20 + min(QWEN_MAX_OUTPUT_TOKENS, answer_tokens) / QWEN_TOKENS_PER_SECOND, 0.0
    workers = min(phase["size"], documents)
    worker_tokens = min(QWEN_MAX_OUTPUT_TOKENS, 250 + 120 * documents / workers)
    waves = math.ceil(workers / QWEN_BATCH)
    plan_out, report_tokens = 60 * workers + 6 * documents, 80 * workers + 30 * answers
    lead_in = 800 + 12 * documents + report_tokens
    lead_out = plan_out + answer_tokens
    seconds = 20 + lead_out / 60 + waves * (15 + worker_tokens / QWEN_TOKENS_PER_SECOND)
    if phase["second_round"]:
        seconds, lead_in, lead_out = seconds * 1.6, lead_in + 2 * report_tokens, lead_out + plan_out / 2
    return seconds, (lead_in * price_in + lead_out * price_out) / 1e6


def remaining(phase, cfg):
    """The (question, trial) pairs this phase still has to run."""
    label = lab.config_label("single" if phase["system"] != "swarm" else "swarm", phase.get("size", 0),
                             phase.get("second_round", False))
    with lab.connect() as conn:
        done = {(r[0], r[1]) for r in conn.execute(
            "SELECT question_id, trial FROM runs WHERE experiment_id = ? AND config = ?", (cfg.resume, label))}
    return [(q, trial) for trial in range(1, cfg.trials + 1) for q in phase["questions"] if (q["id"], trial) not in done]


def print_plan(plan):
    print(f"{'#':>2}  {'phase':<62} {'runs':>4} {'left':>4} {'hours':>6} {'Fable $':>8} {'total h':>8} {'total $':>8}")
    total_hours = total_cost = 0.0
    measured = measured_fable_alone()
    for number, phase, cfg, todo in plan:
        costs = [estimate(phase, q, measured) for q, _ in todo]
        hours = sum(c[0] for c in costs) / 3600 / cfg.parallel_runs
        cost = sum(c[1] for c in costs)
        total_hours, total_cost = total_hours + hours, total_cost + cost
        print(f"{number:>2}  {phase['name']:<62} {len(phase['questions']) * cfg.trials:>4} {len(todo):>4} "
              f"{hours:>6.1f} {cost:>8.2f} {total_hours:>8.1f} {total_cost:>8.2f}")
    print(f"\nEstimate for what is left: about {total_hours:.1f} hours and ${total_cost:.0f} of Fable usage "
          "(rough: within about 50%).\nPhases run top to bottom, so stopping early keeps the most important results.")


def set_aside(run_ids):
    """Move runs lost to an outage into '<experiment>-outage' so a rerun does them again."""
    with lab.connect() as conn:
        conn.execute(f"UPDATE runs SET experiment_id = experiment_id || '-outage' "
                     f"WHERE id IN ({', '.join('?' * len(run_ids))})", run_ids)


def run_phase(phase, cfg, todo):
    """Run one phase. Returns False if it was halted by two failed runs in a row."""
    stop, failed = threading.Event(), []

    def watch(event):
        lab.cli_progress(event)
        if event["type"] != "run_done":
            return
        error = event["row"]["error"] or ""
        if any(marker in error for marker in OUTAGE) and "mock provider" not in error:
            failed.append(event["row"]["id"])
            if len(failed) >= 2:
                stop.set()
        elif not stop.is_set():
            failed.clear()

    lab.run_experiment(cfg, [q for q in phase["questions"] if any(q is t for t, _ in todo)], on_event=watch, stop=stop)
    if stop.is_set():
        set_aside(failed)
        print(f"\nHalted: {len(failed)} runs in a row failed to reach a model. They were set aside and will be "
              "redone.\nCheck the QuietBox (docs/providers.md: QuietBox start-up sheet) and `claude` login, then run this again.")
    return not stop.is_set()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true", help="print the plan and estimate only")
    parser.add_argument("--mock", action="store_true", help="rehearse with the mock provider (experiment ids get a mock- prefix)")
    parser.add_argument("--phases", type=int, nargs="*", help="only these phase numbers")
    parser.add_argument("--trials", type=int, default=1)
    args = parser.parse_args()

    questions = lab.load_questions(QUESTIONS)
    if not questions:
        sys.exit(f"{QUESTIONS.name} is missing. Create it with: python scripts/make_questions.py --suite v3")
    phases = [(n, p) for n, p in enumerate(build_phases(questions), 1) if not args.phases or n in args.phases]
    worker_model = QWEN
    if not args.mock and any(p["system"] != "fable" for _, p in phases):
        try:
            worker_model = lab.list_local_models("tenstorrent")[0]
            print(f"Qwen server at {lab.TENSTORRENT_URL} is serving {worker_model}.")
        except Exception:
            print(f"Nothing is answering at {lab.TENSTORRENT_URL}. See the QuietBox start-up sheet in docs/providers.md.")
            if not args.dry_run:
                sys.exit(1)

    plan = []
    for number, phase in phases:
        cfg = phase_config(phase, args.mock, worker_model, args.trials)
        plan.append((number, phase, cfg, remaining(phase, cfg)))
    print_plan(plan)
    if args.dry_run:
        return
    for number, phase, cfg, todo in plan:
        if not todo:
            continue
        print(f"\n=== Phase {number}: {phase['name']} ===")
        if not run_phase(phase, cfg, todo):
            sys.exit(1)
    print("\nStudy complete. See it with: python -m swarm_lab report --experiment "
          f"{plan[0][2].resume} --by family")


if __name__ == "__main__":
    main()
