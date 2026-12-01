"""The two systems under test: run_single() and run_swarm().

Change the swarm's structure here (add a critic, voting, tools, ...).
"""

import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from .prompts import (
    CONFIDENCE_LEVELS,
    DOC_BLOCK,
    DOC_FOLLOWUP_NOTE,
    DOC_INDEX,
    DOC_PLANNER_NOTE,
    DOC_SYNTH_NOTE,
    FOLLOWUP_SYSTEM,
    PLANNER_SYSTEM,
    SINGLE_SYSTEM,
    STRUCTURED_SYNTH_NOTE,
    STRUCTURED_WORKER_SYSTEM,
    SYNTH_SYSTEM,
    SYNTH_USER,
    WORKER_SYSTEM,
    WORKER_USER,
)
from .providers import ROLE_OWNER, LLMResponse


@dataclass
class RunResult:
    answer: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    llm_calls: int = 0
    n_subtasks: int = 0
    trace: dict = field(default_factory=dict)
    errors: list = field(default_factory=list)
    # [input, output] tokens per role owner, for per-role cost.
    usage: dict = field(default_factory=lambda: {"lead": [0, 0], "worker": [0, 0], "single": [0, 0]})


class CallTracker:
    """Wraps provider calls: counts tokens and calls, turns exceptions into logged errors."""

    def __init__(self, provider, result):
        self.provider, self.result, self.lock = provider, result, threading.Lock()

    def call(self, role, model, system, user):
        started = time.perf_counter()
        try:
            resp, error = self.provider.complete(model, system, user, role=role), None
        except Exception as exc:
            resp, error = LLMResponse(""), f"{role}: {type(exc).__name__}: {exc}"
        if resp.truncated:
            error = f"{role}: output cut off at the {resp.output_tokens}-token cap"
        with self.lock:
            self.result.llm_calls += 1
            self.result.input_tokens += resp.input_tokens
            self.result.output_tokens += resp.output_tokens
            owner = self.result.usage[ROLE_OWNER[role]]
            owner[0] += resp.input_tokens
            owner[1] += resp.output_tokens
            if error:
                self.result.errors.append(error)
        return {
            "text": resp.text, "error": error,
            "input_tokens": resp.input_tokens, "output_tokens": resp.output_tokens,
            "seconds": round(time.perf_counter() - started, 3),
        }


def parse_plan(plan_text, max_subtasks, task, doc_ids=(), fallback=True):
    """Read the planner's JSON reply into [{"subtask": str, "documents": [ids]}].
    Falls back to one subtask holding the whole task (and every document), unless told not to."""
    match = re.search(r"\[.*\]", plan_text or "", re.DOTALL)
    try:
        items = json.loads(match.group(0)) if match else []
    except json.JSONDecodeError:
        items = []
    plan = []
    for item in items if isinstance(items, list) else []:
        assigned = []
        if isinstance(item, dict):
            listed = item.get("documents") or []
            assigned = [str(d) for d in (listed if isinstance(listed, list) else [listed])]
            item = item.get("subtask") or item.get("task") or item.get("description")
        if isinstance(item, str) and item.strip():
            # Also accept ids the lead only mentioned inside the subtask text.
            mentioned = [d for d in doc_ids if re.search(rf"(?<!\w){re.escape(d)}(?!\w)", item)]
            documents = [d for d in dict.fromkeys(assigned + mentioned) if d in doc_ids]
            plan.append({"subtask": item.strip(), "documents": documents})
    return plan[:max_subtasks] or ([{"subtask": task, "documents": list(doc_ids)}] if fallback else [])


def parse_report(text):
    """Read a structured worker reply into [{item, value, quote, confidence}], or None if it has no such list."""
    decoder = json.JSONDecoder()
    for match in re.finditer(r"\[", text or ""):
        try:
            items, _ = decoder.raw_decode(text, match.start())
        except json.JSONDecodeError:
            continue
        if isinstance(items, list) and items and all(isinstance(i, dict) for i in items):
            return [{"item": str(i.get("item", "")), "value": str(i.get("value", "")),
                     "quote": str(i.get("quote") or ""),
                     "confidence": (c if (c := str(i.get("confidence", "")).strip().lower())
                                    in CONFIDENCE_LEVELS else "unknown")}
                    for i in items]
    return None


def render_report(facts):
    return "\n".join(f"{f['item']} | {f['value']} | {f['confidence']} | "
                     + (f'"{f["quote"]}"' if f["quote"] else "-") for f in facts)


def render_documents(documents):
    return "".join(DOC_BLOCK.format(**d) for d in documents)


def run_single(provider, task, model, emit=lambda event: None, documents=None):
    result = RunResult()
    out = CallTracker(provider, result).call("single", model, SINGLE_SYSTEM,
                                             task + render_documents(documents or []))
    result.answer = out["text"]
    result.trace = {"system": "single", "answer": out["text"]}
    return result


def run_swarm(provider, task, lead_model, worker_model, max_subtasks, emit=lambda event: None,
              documents=None, second_round=False, worker_parallel=16, structured=False):
    result = RunResult()
    tracker = CallTracker(provider, result)
    documents = documents or []
    by_id = {d["id"]: d for d in documents}
    index = DOC_INDEX.format(index="\n".join(
        f"{d['id']}: {d['title']} ({len(d['text'].split())} words)" for d in documents)) if documents else ""

    planner_system = PLANNER_SYSTEM.format(n=max_subtasks) + (DOC_PLANNER_NOTE.format() if documents else "")
    plan_call = tracker.call("planner", lead_model, planner_system, task + index)
    plan = parse_plan(plan_call["text"], max_subtasks, task, list(by_id))
    subtasks = [step["subtask"] for step in plan]
    result.n_subtasks = len(plan)
    emit({"type": "plan", "subtasks": subtasks})

    def run_workers(steps, first_index=0):
        def work(position):
            step = steps[position]
            emit({"type": "worker_start", "index": first_index + position})
            prompt = WORKER_USER.format(task=task, subtask=step["subtask"])
            prompt += render_documents([by_id[d] for d in step["documents"]])
            out = tracker.call("worker", worker_model, STRUCTURED_WORKER_SYSTEM if structured else WORKER_SYSTEM,
                               prompt)
            worker = {"subtask": step["subtask"], "documents": step["documents"], "output": out["text"],
                      **{k: out[k] for k in ("error", "input_tokens", "output_tokens", "seconds")}}
            if structured:
                worker["report"] = parse_report(out["text"])
            emit({"type": "worker_done", "index": first_index + position, **worker})
            return worker

        with ThreadPoolExecutor(max_workers=max(1, min(len(steps), worker_parallel))) as pool:
            return list(pool.map(work, range(len(steps))))

    def report(workers, name="Worker"):
        return "\n\n".join(
            f"[{name} {i + 1}] Subtask: {w['subtask']}\nResult: "
            + (render_report(w["report"]) if w.get("report") else w["output"] or "(worker failed: no output)")
            for i, w in enumerate(workers))

    workers = run_workers(plan)
    results_text = report(workers)

    followup = None
    if second_round:
        system = FOLLOWUP_SYSTEM.format(n=max_subtasks) + (DOC_FOLLOWUP_NOTE.format() if documents else "")
        call = tracker.call("followup", lead_model, system, SYNTH_USER.format(task=task, results=results_text) + index)
        steps = parse_plan(call["text"], max_subtasks, task, list(by_id), fallback=False)
        emit({"type": "followup", "subtasks": [step["subtask"] for step in steps]})
        followup = {"plan_raw": call["text"], "subtasks": [step["subtask"] for step in steps],
                    "workers": run_workers(steps, first_index=len(plan))}
        if steps:
            results_text += "\n\n" + report(followup["workers"], "Follow-up worker")

    synth_system = (SYNTH_SYSTEM + (DOC_SYNTH_NOTE if documents else "")
                    + (STRUCTURED_SYNTH_NOTE if structured else ""))
    synth = tracker.call("synthesizer", lead_model, synth_system,
                         SYNTH_USER.format(task=task, results=results_text))
    emit({"type": "synthesis", "text": synth["text"], "error": synth["error"]})

    assigned = {d for step in plan for d in step["documents"]}
    result.answer = synth["text"]
    result.trace = {
        "system": "swarm", "max_subtasks": max_subtasks,
        "plan_raw": plan_call["text"], "subtasks": subtasks,
        "workers": workers, "synthesis": synth["text"],
        "unassigned_documents": [d for d in by_id if d not in assigned],
        # Rounds of workers that actually ran; `followup` is None when the second round is off.
        "rounds": 2 if followup and followup["workers"] else 1, "followup": followup,
        "structured_reports": structured,
    }
    if structured:
        all_workers = workers + (followup["workers"] if followup else [])
        facts = [f for w in all_workers for f in w["report"] or []]
        result.trace["report_stats"] = {
            "unparsed_workers": sum(w["report"] is None for w in all_workers),
            **{level: sum(f["confidence"] == level for f in facts) for level in CONFIDENCE_LEVELS + ("unknown",)}}
    if result.trace["unassigned_documents"]:
        result.errors.append(f"planner: {len(result.trace['unassigned_documents'])} of {len(by_id)} "
                             "documents were not given to any worker")
    return result
