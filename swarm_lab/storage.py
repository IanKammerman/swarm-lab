"""Results storage: one SQLite table, one row per run, the full trace kept as JSON."""

import json
import sqlite3

from .config import DB_PATH

RUN_COLUMNS = [
    "experiment_id", "created_at", "provider", "system", "swarm_size", "config",
    "lead_model", "worker_model", "question_id", "question_type", "task", "expected",
    "trial", "answer", "score", "correct", "found", "missed",
    "input_tokens", "output_tokens", "llm_calls", "n_subtasks", "seconds", "error", "trace",
    "lead_tokens", "worker_tokens", "cost_usd",
    "question_family", "question_tier", "question_size",
]
JSON_COLUMNS = ("expected", "found", "missed", "trace")


def connect(db_path=None):
    conn = sqlite3.connect(db_path or DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute(
        "CREATE TABLE IF NOT EXISTS runs (id INTEGER PRIMARY KEY AUTOINCREMENT, "
        + ", ".join(RUN_COLUMNS) + ")"
    )
    existing = {r[1] for r in conn.execute("PRAGMA table_info(runs)")}
    for column in RUN_COLUMNS:
        if column not in existing:  # databases created by an older version
            conn.execute(f"ALTER TABLE runs ADD COLUMN {column}")
    return conn


def save_run(row, db_path=None):
    values = [json.dumps(row[c]) if c in JSON_COLUMNS else row[c] for c in RUN_COLUMNS]
    with connect(db_path) as conn:
        cur = conn.execute(
            f"INSERT INTO runs ({', '.join(RUN_COLUMNS)}) VALUES ({', '.join('?' * len(RUN_COLUMNS))})",
            values,
        )
        return cur.lastrowid


def load_runs(experiment_ids=None, db_path=None):
    query, params = "SELECT * FROM runs", []
    if experiment_ids:
        query += f" WHERE experiment_id IN ({', '.join('?' * len(experiment_ids))})"
        params = list(experiment_ids)
    with connect(db_path) as conn:
        rows = [dict(r) for r in conn.execute(query + " ORDER BY id", params)]
    for row in rows:
        for col in JSON_COLUMNS:
            row[col] = json.loads(row[col]) if row[col] else None
        row["correct"] = bool(row["correct"])
    return rows


def list_experiments(db_path=None):
    with connect(db_path) as conn:
        return [dict(r) for r in conn.execute(
            "SELECT experiment_id, MIN(created_at) AS started, provider, COUNT(*) AS runs "
            "FROM runs GROUP BY experiment_id ORDER BY started DESC")]
