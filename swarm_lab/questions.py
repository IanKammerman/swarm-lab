"""Load, validate and save question sets (JSON Lines files in questions/)."""

import json
from pathlib import Path

from .config import QUESTION_EXTRAS, QUESTION_TYPES, QUESTIONS_DIR, QUESTIONS_PATH


def question_files():
    """Every question set in questions/, the default one first."""
    return sorted(QUESTIONS_DIR.glob("questions*.jsonl"), key=lambda p: (p != QUESTIONS_PATH, p.name))


def load_questions(path=None):
    path = Path(path or QUESTIONS_PATH)
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def validate_questions(questions):
    problems, seen = [], set()
    for i, q in enumerate(questions, 1):
        qid = str(q.get("id") or "").strip()
        if not qid:
            problems.append(f"row {i}: missing id")
        elif qid in seen:
            problems.append(f"row {i}: duplicate id {qid!r}")
        seen.add(qid)
        if q.get("type") not in QUESTION_TYPES:
            problems.append(f"row {i}: type must be one of {QUESTION_TYPES}")
        if not str(q.get("task") or "").strip():
            problems.append(f"row {i}: missing task")
        if not q.get("expected"):
            problems.append(f"row {i}: needs at least one expected keyword")
        if "evaluation" in q:
            from .benchmark_scoring import validate_evaluation
            try:
                validate_evaluation(q["evaluation"])
            except (ValueError, TypeError, AttributeError) as exc:
                problems.append(f"row {i}: {exc}")
    return problems


def save_questions(questions, path=None):
    problems = validate_questions(questions)
    if problems:
        raise ValueError("; ".join(problems))
    keys = ("id", "type", "task", "expected") + QUESTION_EXTRAS
    lines = [json.dumps({k: q[k] for k in keys if k in q}, ensure_ascii=False) for q in questions]
    Path(path or QUESTIONS_PATH).write_text("\n".join(lines) + "\n", encoding="utf-8")
