"""Pieces shared by the UI pages: the background job, page links and small widgets."""

import threading

import pandas as pd
import streamlit as st

import swarm_lab as lab

# Filled by app.py so pages can link to each other without importing one another.
PAGES = {}


API_KEY_ENV = {"anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY"}
PROVIDERS = ["mock", "anthropic", "claude-code", "openai", "ollama", "tenstorrent"]
ROLES = [("lead", "Lead", "Plans the subtasks and writes the final answer."),
         ("worker", "Workers", "Each solves one subtask."),
         ("single", "Single agent", "The baseline: one call, no swarm.")]
# Offered in a dropdown; any other model id can still be typed in.
CLAUDE_MODELS = ["claude-opus-5-5", "claude-fable-5-2", "claude-sonnet-5-5", "claude-haiku-5-5"]
KNOWN_MODELS = {"anthropic": CLAUDE_MODELS, "claude-code": CLAUDE_MODELS}
SERIES_COLORS = {"light": ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#6250d6"],
                 "dark": ["#3987e5", "#d95926", "#199e70", "#c98500", "#8474e8"]}
COMPACT_ABOVE = 16  # more workers than this are shown as a table, not as cards
WORKER_STATUS = {"waiting": ":gray-badge[waiting]", "working": ":blue-badge[working]",
                 "done": ":green-badge[done]", "failed": ":red-badge[failed]"}


class Job:
    """Runs an experiment in a background thread and keeps the state the live view draws."""

    def __init__(self, cfg, questions):
        self.cfg = cfg
        self.experiment_id, self.total, self.done = None, 0, 0
        self.current, self.swarm_view, self.completed = None, None, []
        self.finished, self.fatal = False, None
        self.stop = threading.Event()
        threading.Thread(target=self._run, args=(questions,), daemon=True).start()

    def _run(self, questions):
        try:
            lab.run_experiment(self.cfg, questions, on_event=self.handle, stop=self.stop)
        except Exception as exc:
            self.fatal = f"{type(exc).__name__}: {exc}"
        finally:
            self.finished = True

    def handle(self, event):
        kind = event["type"]
        if kind == "experiment_start":
            self.experiment_id, self.total = event["experiment_id"], event["total"]
        elif kind == "run_start":
            self.current = {**event, "subtasks": None, "workers": [], "followups": None,
                            "synthesis": None, "row": None}
            if event["system"] == "swarm":
                self.swarm_view = self.current
        elif kind == "plan":
            self.current["workers"] = [{"subtask": s, "status": "waiting", "output": ""}
                                       for s in event["subtasks"]]
            self.current["subtasks"] = event["subtasks"]
        elif kind == "followup":
            self.current["followups"] = len(event["subtasks"])
            self.current["workers"] += [{"subtask": s, "status": "waiting", "output": "", "followup": True}
                                        for s in event["subtasks"]]
        elif kind == "worker_start":
            self.current["workers"][event["index"]]["status"] = "working"
        elif kind == "worker_done":
            self.current["workers"][event["index"]].update(
                status="failed" if event["error"] else "done",
                output=event["output"] or event["error"])
        elif kind == "synthesis":
            self.current["synthesis"] = event["text"] or f"(failed: {event['error']})"
        elif kind == "run_done":
            if self.current is not None and self.cfg.parallel_runs <= 1:
                self.current["row"] = event["row"]
            self.completed.append(event["row"])
            self.done += 1


def job_running():
    job = st.session_state.get("job")
    return job is not None and not job.finished


def keyword_badges(found, missed):
    parts = [f":green-badge[✓ {kw}]" for kw in found] + [f":red-badge[✗ {kw}]" for kw in missed]
    return " ".join(parts) or "_no expected keywords_"


def run_table(rows):
    return pd.DataFrame([{
        "Run": r["id"], "Question": r["question_id"], "Type": r["question_type"],
        "Tier": r.get("question_tier"),
        "Config": r["config"], "Trial": r["trial"], "Result": "✓ correct" if r["correct"] else "✗ missed",
        "Score": r["score"], "Tokens": r["input_tokens"] + r["output_tokens"], "Calls": r["llm_calls"],
        "Cost $": r.get("cost_usd"), "Subtasks": r["n_subtasks"], "Seconds": r["seconds"],
        "Error": r["error"],
    } for r in rows])


def question_set_picker(key):
    files = lab.question_files()
    return st.selectbox("Question set", files, format_func=lambda path: path.name, key=key)


def page_title(title, subtitle):
    st.title(title)
    st.caption(subtitle)


def experiment_picker(key, multiple=True):
    experiments = lab.list_experiments()
    if not experiments:
        st.info("No saved runs yet. Run an experiment from Setup.")
        return []
    labels = {e["experiment_id"]: f"{e['experiment_id']} ({e['runs']} runs)" for e in experiments}
    if multiple:
        return st.multiselect("Experiments", list(labels), default=list(labels)[:1],
                              format_func=labels.get, key=key)
    return [st.selectbox("Experiment", list(labels), format_func=labels.get, key=key)]
