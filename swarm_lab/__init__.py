"""Swarm Lab: compare a single LLM agent against orchestrator-worker swarms.

CLI:  python -m swarm_lab run --provider mock --sizes 2 4 8 --trials 2
      python -m swarm_lab report
UI:   streamlit run app.py
"""

from .analysis import (
    GROUPINGS,
    call_cost,
    format_summary,
    head_to_head,
    model_set,
    run_label,
    several_model_sets,
    summarize,
    wilson_interval,
)
from .cli import cli_progress, main
from .config import (
    DB_PATH,
    DEFAULT_MODELS,
    FREE_PROVIDERS,
    LOCAL_MAX_OUTPUT_TOKENS,
    LOCAL_PROVIDERS,
    MAX_OUTPUT_TOKENS,
    OLLAMA_URL,
    PRICES,
    QUESTION_EXTRAS,
    QUESTION_TYPES,
    QUESTIONS_DIR,
    QUESTIONS_PATH,
    ROOT,
    TENSTORRENT_URL,
    TIERS,
)
from .experiment import ExperimentConfig, config_label, estimate_llm_calls, run_experiment
from .grading import grade, grade_answer, keyword_found, normalize
from .providers import (
    PROVIDERS,
    ROLE_OWNER,
    AnthropicProvider,
    ClaudeCodeProvider,
    LLMResponse,
    MockProvider,
    OllamaProvider,
    OpenAIProvider,
    RoleRouter,
    TenstorrentProvider,
    get_provider,
    list_local_models,
)
from .questions import load_questions, question_files, save_questions, validate_questions
from .storage import connect, list_experiments, load_runs, save_run
from .swarm import RunResult, parse_plan, parse_report, run_single, run_swarm

__version__ = "0.1.0"
