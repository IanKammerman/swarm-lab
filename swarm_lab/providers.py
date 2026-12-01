"""Model providers. Each one turns (model, system, user) into an LLMResponse.

To add a provider: write a class with complete(), add it to PROVIDERS below, and give it
default models in config.DEFAULT_MODELS.
"""

import json
import os
import random
import re
import subprocess
import tempfile
import time
import urllib.request
from dataclasses import dataclass

from .config import LOCAL_MAX_OUTPUT_TOKENS, LOCAL_PROVIDERS, MAX_OUTPUT_TOKENS, OLLAMA_URL, TENSTORRENT_URL
from .grading import keyword_found, normalize
from .prompts import STRUCTURED_WORKER_SYSTEM
from .questions import load_questions, question_files


@dataclass
class LLMResponse:
    text: str
    input_tokens: int = 0
    output_tokens: int = 0
    truncated: bool = False  # stopped by the output-token cap, not by the model


class AnthropicProvider:
    def __init__(self):
        import anthropic
        self.client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY

    def complete(self, model, system, user, role=None):
        # No refusal fallbacks: a silent model swap would corrupt the comparison.
        msg = self.client.messages.create(
            model=model,
            max_tokens=MAX_OUTPUT_TOKENS,
            system=system,
            messages=[{"role": "user", "content": user}],
        )
        if msg.stop_reason == "refusal":
            raise RuntimeError("model refused the request")
        text = "".join(b.text for b in msg.content if b.type == "text")
        return LLMResponse(text, msg.usage.input_tokens, msg.usage.output_tokens,
                           truncated=msg.stop_reason == "max_tokens")


class ClaudeCodeProvider:
    """Claude models through the local `claude` command line, using its existing login.
    No API key needed. Each call carries a few hundred tokens of Claude Code overhead."""

    def complete(self, model, system, user, role=None):
        proc = subprocess.run(
            ["claude", "-p", "--model", model, "--system-prompt", system, "--tools", "",
             "--strict-mcp-config", "--setting-sources", "", "--no-session-persistence",
             "--output-format", "json"],
            input=user, capture_output=True, text=True, timeout=900,
            cwd=tempfile.gettempdir(),  # keep project instruction files out of the prompt
        )
        try:
            data = json.loads(proc.stdout)
        except json.JSONDecodeError:
            raise RuntimeError((proc.stderr or proc.stdout or "no output from claude").strip()[:300])
        data = data[-1] if isinstance(data, list) else data
        if data.get("is_error") or data.get("subtype") != "success":
            raise RuntimeError(str(data.get("result") or data.get("subtype"))[:300])
        usage = data.get("usage") or {}
        input_tokens = sum(usage.get(k) or 0 for k in
                           ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
        return LLMResponse(data.get("result") or "", input_tokens, usage.get("output_tokens") or 0)


class OpenAIProvider:
    max_output_tokens = MAX_OUTPUT_TOKENS

    def __init__(self, **client_options):
        import openai
        self.client = openai.OpenAI(**client_options)  # reads OPENAI_API_KEY by default

    def request_options(self, role):
        return {}

    def complete(self, model, system, user, role=None):
        resp = self.client.chat.completions.create(
            model=model,
            max_completion_tokens=self.max_output_tokens,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            **self.request_options(role),
        )
        usage = resp.usage
        return LLMResponse(
            resp.choices[0].message.content or "",
            usage.prompt_tokens if usage else 0,
            usage.completion_tokens if usage else 0,
            truncated=resp.choices[0].finish_reason == "length",
        )


class OllamaProvider(OpenAIProvider):
    """Local models through Ollama's OpenAI-compatible endpoint. No API key needed."""

    max_output_tokens = LOCAL_MAX_OUTPUT_TOKENS

    def __init__(self):
        super().__init__(base_url=f"{OLLAMA_URL}/v1", api_key="ollama")


class TenstorrentProvider(OpenAIProvider):
    """Models served on Tenstorrent hardware by tt-inference-server (OpenAI-compatible)."""

    max_output_tokens = LOCAL_MAX_OUTPUT_TOKENS
    worker_thinking = False

    def __init__(self):
        super().__init__(base_url=f"{TENSTORRENT_URL}/v1", api_key=os.environ.get("TT_API_KEY", "none"))

    def request_options(self, role):
        if role == "worker" and not self.worker_thinking:
            return {"extra_body": {"chat_template_kwargs": {"enable_thinking": False}}}
        return {}


def list_local_models(provider):
    """Model names a local server offers; raises if the server is not reachable."""
    url, key, field = {
        "ollama": (f"{OLLAMA_URL}/api/tags", "models", "name"),
        "tenstorrent": (f"{TENSTORRENT_URL}/v1/models", "data", "id"),
    }[provider]
    with urllib.request.urlopen(url, timeout=3) as resp:
        return sorted(m[field] for m in json.load(resp).get(key, []))


class MockProvider:
    """Offline fake. Looks up the answer key and drops keywords at random so
    the dashboards have something to show. Its accuracy numbers mean nothing."""

    KEYWORD_RECALL = {"single": 0.93, "worker": 0.85}
    FAILURE_RATE = 0.02
    MAX_DELAY = 0.3

    def __init__(self, questions=None):
        if questions is None:
            questions = [q for path in question_files() for q in load_questions(path)]
        self.answer_key = {}
        for q in questions:
            self.answer_key.setdefault(q["task"], []).append(q)

    def _expected(self, prompt):
        for task, candidates in self.answer_key.items():
            if task in prompt:
                # Document sets reuse one task wording, so the documents in view pick the question.
                seen = [q for q in candidates if any(d["text"] in prompt for d in q.get("documents", []))]
                keywords = [kw.split("|")[0] for q in seen[:1] or candidates for kw in q["expected"]]
                return task, list(dict.fromkeys(keywords))
        return "", []

    def complete(self, model, system, user, role=None):
        time.sleep(random.uniform(0.05, self.MAX_DELAY))
        if random.random() < self.FAILURE_RATE:
            raise RuntimeError("mock provider: simulated API failure")
        task, expected = self._expected(user)
        if role == "planner":
            size = re.search(r"at most (\d+)", system)
            n = int(size.group(1)) if size else 2
            doc_ids = re.findall(r"^(\S+): .* \(\d+ words\)$", user, re.MULTILINE)
            if doc_ids:
                text = json.dumps([{"subtask": f"Part {i + 1} of {n}: {task}", "documents": doc_ids[i::n]}
                                   for i in range(min(n, len(doc_ids)))])
            else:
                text = json.dumps([f"Part {i + 1} of {n}: {task or user}" for i in range(n)])
        elif role == "followup":
            doc_ids = re.findall(r"^(\S+): .* \(\d+ words\)$", user, re.MULTILINE)
            text = json.dumps([{"subtask": f"Check again: {task}", "documents": doc_ids[:2]}] if doc_ids
                              else [f"Check again: {task or 'the task'}"])
        elif role == "synthesizer":
            worker_text = normalize(user.replace(task, ""))
            kept = [kw for kw in expected if keyword_found(kw, worker_text)]
            text = "Mock synthesis. Final answer: " + ", ".join(kept or ["unknown"])
        else:
            recall = self.KEYWORD_RECALL.get(role, 0.9)
            kept = [kw for kw in expected if random.random() < recall]
            text = "Mock answer: " + ", ".join(kept or ["unknown"])
            if role == "worker" and system == STRUCTURED_WORKER_SYSTEM:
                text = json.dumps([{"item": "mock", "value": kw, "quote": "", "confidence": "high"}
                                   for kw in kept] or [{"item": "mock", "value": "unknown", "confidence": "low"}])
        return LLMResponse(text, len(system + user) // 4, len(text) // 4)


PROVIDERS = {
    "anthropic": AnthropicProvider,
    "openai": OpenAIProvider,
    "claude-code": ClaudeCodeProvider,
    "ollama": OllamaProvider,
    "tenstorrent": TenstorrentProvider,
    "mock": MockProvider,
}
# Which of the three configurable roles pays for each kind of call.
ROLE_OWNER = {"planner": "lead", "followup": "lead", "synthesizer": "lead",
              "worker": "worker", "single": "single"}


def get_provider(name):
    if name not in PROVIDERS:
        raise ValueError(f"unknown provider {name!r}; choose from {sorted(PROVIDERS)}")
    return PROVIDERS[name]()


class RoleRouter:
    """Sends each role's calls to its own provider, so the lead and workers can differ."""

    def __init__(self, provider_names, local_max_output_tokens=LOCAL_MAX_OUTPUT_TOKENS, worker_thinking=False):
        made = {name: get_provider(name) for name in set(provider_names.values())}
        for name, provider in made.items():
            if name in LOCAL_PROVIDERS:
                provider.max_output_tokens = local_max_output_tokens
            if name == "tenstorrent":
                provider.worker_thinking = worker_thinking
        self.providers = {role: made[name] for role, name in provider_names.items()}

    def complete(self, model, system, user, role=None):
        return self.providers[ROLE_OWNER[role]].complete(model, system, user, role=role)
