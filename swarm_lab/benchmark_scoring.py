"""Pinned upstream metrics for the public benchmark pilot sets.

Source code and licenses live in benchmarks/vendor; scripts/setup_benchmarks.py pins revisions.
Only selected pure functions are loaded from monolithic upstream scripts, avoiding
their CLI side effects and heavyweight model-serving imports.
"""
import ast
import collections
import functools
import importlib
import re
import string
import sys

from .config import ROOT

VENDOR = ROOT / "benchmarks" / "vendor"
SCORERS = {"longbench_v2", "musique_answer", "ruler_all", "livebench_reasoning"}


@functools.lru_cache(maxsize=None)
def upstream_functions(relative_path, names):
    path = VENDOR / relative_path
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    nodes = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names]
    if {n.name for n in nodes} != set(names):
        raise RuntimeError(f"Upstream scorer changed: {path}")
    namespace = {"re": re, "string": string, "collections": collections}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(path), "exec"), namespace)
    return namespace


def final_short_answer(answer):
    # Adapter contract: only the final line is scored for MuSiQue. Do not scan
    # the reasoning for an answer-key match.
    matches = re.findall(r"^Final answer:\s*(.*?)\s*$", answer, re.M | re.I)
    return matches[-1].strip() if matches else answer.strip()


def grade_benchmark(answer, evaluation):
    answer = answer or ""
    kind = evaluation["scorer"]
    refs = evaluation["answers"]
    prediction = answer
    if kind == "longbench_v2":
        funcs = upstream_functions("longbench/pred.py", ("extract_answer",))
        prediction = funcs["extract_answer"](answer)
        score = float(prediction == refs[0])
        metrics = {"accuracy": score}
        correct = bool(score)
    elif kind == "musique_answer":
        funcs = upstream_functions("musique/metrics/answer.py", (
            "normalize_answer", "get_tokens", "compute_exact", "compute_f1"))
        prediction = final_short_answer(answer)
        em = max(funcs["compute_exact"](ref, prediction) for ref in refs)
        score = max(funcs["compute_f1"](ref, prediction) for ref in refs)
        metrics = {"answer_em": em, "answer_f1": score}
        correct = bool(em)
    elif kind == "ruler_all":
        funcs = upstream_functions("ruler/scripts/eval/synthetic/constants.py", ("string_match_all",))
        score = funcs["string_match_all"]([answer], [refs]) / 100
        metrics = {"recall": score}
        correct = score == 1.0
    elif kind == "livebench_reasoning":
        vendor = str(VENDOR / "livebench")
        if vendor not in sys.path:
            sys.path.insert(0, vendor)
        task = evaluation["task"]
        functions = {"spatial": "spatial_process_results", "web_of_lies_v2": "web_of_lies_process_results",
                     "zebra_puzzle": "get_zebra_puzzle_evaluator"}
        if task not in functions:
            raise ValueError(f"Unsupported LiveBench task: {task}")
        module = importlib.import_module(f"livebench.process_results.reasoning.{task}.utils")
        scorer = getattr(module, functions[task])
        if task == "zebra_puzzle":
            scorer = scorer(evaluation["release_date"])
        score = float(scorer(refs[0], answer))
        metrics = {"livebench_score": score}
        correct = score == 1.0
    else:
        raise ValueError(f"Unknown benchmark scorer: {kind}")
    return {"score": score, "correct": correct,
            "found": refs if correct else [], "missed": [] if correct else refs,
            "metrics": metrics, "prediction": prediction}


def validate_evaluation(evaluation):
    if evaluation.get("scorer") not in SCORERS:
        raise ValueError("Unknown benchmark scorer")
    refs = evaluation.get("answers")
    if not isinstance(refs, list) or not refs or not all(isinstance(x, str) and x for x in refs):
        raise ValueError("Benchmark answers must be a nonempty list of strings")
    if evaluation["scorer"] == "livebench_reasoning":
        if evaluation.get("task") not in {"spatial", "web_of_lies_v2", "zebra_puzzle"}:
            raise ValueError("Unsupported LiveBench reasoning task")
        if not evaluation.get("release_date"):
            raise ValueError("LiveBench release date is required")
