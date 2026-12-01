"""Experiment runner: every (trial, question, system) combination, each saved as one run."""

import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime

from .analysis import call_cost
from .config import DEFAULT_MODELS, LOCAL_MAX_OUTPUT_TOKENS
from .grading import grade_answer
from .providers import RoleRouter
from .questions import validate_questions
from .storage import load_runs, save_run
from .swarm import RunResult, run_single, run_swarm


@dataclass
class ExperimentConfig:
    provider: str = "mock"
    lead_model: str = ""
    worker_model: str = ""
    single_model: str = ""
    # Leave blank to use `provider` for that role.
    lead_provider: str = ""
    worker_provider: str = ""
    single_provider: str = ""
    swarm_sizes: list = field(default_factory=lambda: [2, 4, 8])
    trials: int = 1
    include_single: bool = True
    name: str = ""
    # More than 1 runs several runs at once: faster, but per-run timings share the hardware.
    parallel_runs: int = 1
    # An experiment id to continue: runs it already has are skipped.
    resume: str = ""
    # Let the lead send follow-up subtasks after the first reports (configs are labelled "-r2").
    second_round: bool = False
    # Workers reply with JSON facts (value, quote, confidence); configs are labelled "-sr".
    structured_reports: bool = False
    # Worker calls in flight at once inside one swarm; match what the worker server can batch.
    worker_parallel: int = 16
    local_max_output_tokens: int = LOCAL_MAX_OUTPUT_TOKENS
    # Tenstorrent workers answer without a reasoning pass unless this is set.
    worker_thinking: bool = False

    def __post_init__(self):
        if self.local_max_output_tokens < 1:
            raise ValueError("Local output token limit must be positive")
        self.lead_provider = self.lead_provider or self.provider
        self.worker_provider = self.worker_provider or self.provider
        self.single_provider = self.single_provider or self.provider
        self.lead_model = self.lead_model or DEFAULT_MODELS[self.lead_provider]["lead"]
        self.worker_model = self.worker_model or DEFAULT_MODELS[self.worker_provider]["worker"]
        self.single_model = self.single_model or DEFAULT_MODELS[self.single_provider]["lead"]

    def role_providers(self):
        return {"lead": self.lead_provider, "worker": self.worker_provider, "single": self.single_provider}

    def provider_label(self, system):
        if system == "single":
            return self.single_provider
        return "+".join(dict.fromkeys([self.lead_provider, self.worker_provider]))

    def run_cost(self, usage):
        parts = [call_cost(self.lead_provider, self.lead_model, *usage["lead"]),
                 call_cost(self.worker_provider, self.worker_model, *usage["worker"]),
                 call_cost(self.single_provider, self.single_model, *usage["single"])]
        return None if None in parts else round(sum(parts), 6)

    def systems(self):
        return ([("single", 0)] if self.include_single else []) + [("swarm", n) for n in self.swarm_sizes]


def config_label(system, size, second_round=False, structured=False):
    if system == "single":
        return "single"
    return f"swarm-{size}" + ("-sr" if structured else "") + ("-r2" if second_round else "")


def estimate_llm_calls(cfg, n_questions):
    """Upper bound: a swarm of size N makes 1 plan + up to N worker + 1 synthesis calls,
    and a second round adds 1 follow-up plan + up to N more worker calls."""
    swarm_calls = lambda size: (2 * size + 3) if cfg.second_round else size + 2
    per_question = sum(1 if system == "single" else swarm_calls(size) for system, size in cfg.systems())
    return per_question * n_questions * cfg.trials


def run_experiment(cfg, questions, on_event=None, stop=None, db_path=None):
    """Run every (trial, question, system) combination and save each run. Returns the experiment id."""
    emit = on_event or (lambda event: None)
    problems = validate_questions(questions)
    if problems:
        raise ValueError("; ".join(problems))
    # Fail before inference if a benchmark's scorer is missing or incompatible.
    for q in questions:
        if q.get("evaluation"):
            grade_answer("", q["expected"], q["evaluation"])
    provider = RoleRouter(cfg.role_providers(), cfg.local_max_output_tokens, cfg.worker_thinking)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    experiment_id = cfg.resume or f"{stamp}-{cfg.name or cfg.provider_label('swarm')}-{uuid.uuid4().hex[:4]}"
    jobs = [(trial, q, system, size) for trial in range(1, cfg.trials + 1)
            for q in questions for system, size in cfg.systems()]
    if cfg.resume:
        done = {(r["question_id"], r["config"], r["trial"]) for r in load_runs([cfg.resume], db_path)}
        jobs = [j for j in jobs if (j[1]["id"], config_label(j[2], j[3], cfg.second_round, cfg.structured_reports), j[0])
                not in done]
    emit({"type": "experiment_start", "experiment_id": experiment_id, "total": len(jobs)})

    def execute(job):
        trial, q, system, size = job
        if stop is not None and stop.is_set():
            return
        # Step-by-step events only make sense when one run is active at a time.
        run_emit = emit if cfg.parallel_runs <= 1 else (lambda event: None)
        label = config_label(system, size, cfg.second_round, cfg.structured_reports)
        run_emit({"type": "run_start", "config": label, "system": system, "swarm_size": size,
                  "question": q, "trial": trial})
        started = time.perf_counter()
        try:
            if system == "single":
                result = run_single(provider, q.get("single_prompt", q["task"]), cfg.single_model, run_emit,
                                    None if "single_prompt" in q else q.get("documents"))
            else:
                result = run_swarm(provider, q["task"], cfg.lead_model, cfg.worker_model, size, run_emit,
                                   q.get("documents"), cfg.second_round, cfg.worker_parallel,
                                   cfg.structured_reports)
        except Exception as exc:  # keep the experiment alive whatever a run does
            result = RunResult(errors=[f"run crashed: {type(exc).__name__}: {exc}"])
        seconds = time.perf_counter() - started
        graded = grade_answer(result.answer, q["expected"], q.get("evaluation"))
        result.trace["local_max_output_tokens"] = cfg.local_max_output_tokens
        result.trace["worker_thinking"] = cfg.worker_thinking
        if q.get("evaluation"):
            result.trace["evaluation"] = q["evaluation"]
            result.trace["grading"] = graded
        usage = result.usage
        row = {
            "experiment_id": experiment_id,
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "provider": cfg.provider_label(system), "system": system, "swarm_size": size, "config": label,
            "lead_model": cfg.single_model if system == "single" else cfg.lead_model,
            "worker_model": "" if system == "single" else cfg.worker_model,
            "question_id": q["id"], "question_type": q["type"], "task": q["task"],
            "expected": q["expected"], "trial": trial, "answer": result.answer,
            "score": graded["score"], "correct": int(graded["correct"]),
            "found": graded["found"], "missed": graded["missed"],
            "input_tokens": result.input_tokens, "output_tokens": result.output_tokens,
            "llm_calls": result.llm_calls, "n_subtasks": result.n_subtasks,
            "seconds": round(seconds, 3), "error": "; ".join(result.errors),
            "trace": result.trace,
            "lead_tokens": sum(usage["lead"]) + sum(usage["single"]),
            "worker_tokens": sum(usage["worker"]),
            "cost_usd": cfg.run_cost(usage),
            "question_family": q.get("family"), "question_tier": q.get("tier"),
            "question_size": q.get("size"),
        }
        row["id"] = save_run(row, db_path)
        emit({"type": "run_done", "row": row})

    if cfg.parallel_runs <= 1:
        for job in jobs:
            execute(job)
    else:
        with ThreadPoolExecutor(max_workers=cfg.parallel_runs) as pool:
            list(pool.map(execute, jobs))

    emit({"type": "experiment_done", "experiment_id": experiment_id})
    return experiment_id
