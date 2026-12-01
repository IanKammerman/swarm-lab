"""Paths, default models, prices and limits. Most one-line tweaks start here."""

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
QUESTIONS_DIR = ROOT / "questions"
QUESTIONS_PATH = QUESTIONS_DIR / "questions_v3.jsonl"
DB_PATH = Path(os.environ.get("SWARM_LAB_DB", ROOT / "results.db"))

QUESTION_TYPES = ["parallel", "sequential", "mixed", "fan-in", "cross-doc"]
TIERS = ["easy", "medium", "hard"]
# Optional per-question fields, kept when present and used to break results down.
QUESTION_EXTRAS = ("family", "size", "tier", "core", "documents", "evaluation", "single_prompt")

# Lead and single-agent use the strong model, workers the cheap one.
DEFAULT_MODELS = {
    "anthropic": {"lead": "claude-opus-5-5", "worker": "claude-haiku-5-5"},
    "openai": {"lead": "gpt-5", "worker": "gpt-5-mini"},
    "claude-code": {"lead": "claude-fable-5-2", "worker": "claude-haiku-5-5"},
    "ollama": {"lead": "llama3.2", "worker": "llama3.2"},
    "tenstorrent": {"lead": "meta-llama/Llama-3.1-8B-Instruct", "worker": "meta-llama/Llama-3.1-8B-Instruct"},
    "mock": {"lead": "mock-strong", "worker": "mock-cheap"},
}

MAX_OUTPUT_TOKENS = 16000
# Small local models can loop until the context window is full; keep their cap tight.
LOCAL_MAX_OUTPUT_TOKENS = int(os.environ.get("SWARM_LAB_LOCAL_MAX_TOKENS", 4096))

OLLAMA_URL = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")
# A tt-inference-server (vLLM) started with --no-auth, usually reached through an SSH port forward.
TENSTORRENT_URL = os.environ.get("TT_SERVER_URL", "http://localhost:8000").rstrip("/")

# Dollars per million tokens (input, output). Add the hosted models you use.
PRICES = {
    "claude-fable-5-2": (8.00, 40.00),
    "claude-opus-5-5": (4.00, 20.00),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-haiku-5-5": (0.10, 0.50),
}
FREE_PROVIDERS = {"mock", "ollama", "tenstorrent"}  # run on your own hardware
LOCAL_PROVIDERS = {"ollama", "tenstorrent"}
