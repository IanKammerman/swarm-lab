"""Turn saved runs into numbers: accuracy with confidence intervals, cost, head-to-head."""

from .config import FREE_PROVIDERS, PRICES, TIERS


def short_model(name):
    return (name or "").split("/")[-1].replace("-Instruct", "").replace("claude-", "")


def model_set(row):
    lead, worker = short_model(row["lead_model"]), short_model(row["worker_model"])
    if row["system"] == "single" or lead == worker:
        return lead
    return f"{lead} lead, {worker} workers"


def call_cost(provider, model, input_tokens, output_tokens):
    """Dollar cost of some tokens, or None when the model's price is not in PRICES."""
    if provider in FREE_PROVIDERS or not (input_tokens or output_tokens):
        return 0.0
    if model not in PRICES:
        return None
    price_in, price_out = PRICES[model]
    return (input_tokens * price_in + output_tokens * price_out) / 1_000_000


def mean(values):
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else None


def wilson_interval(successes, n, z=1.96):
    """95% confidence interval for a proportion; behaves well for small n and 0% / 100%."""
    if n == 0:
        return 0.0, 1.0
    p = successes / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5) / (1 + z * z / n)
    return max(0.0, centre - half), min(1.0, centre + half)


def several_model_sets(rows):
    return len({(r["system"], model_set(r)) for r in rows}) > len({r["system"] for r in rows})


def run_label(row, with_models):
    return f"{row['config']} · {model_set(row)}" if with_models else row["config"]


GROUPINGS = {"type": "question_type", "family": "question_family", "tier": "question_tier"}


def summarize(rows, by="type"):
    """Aggregate runs per (config, models, group). `by` is "type", "family", "tier" or None.
    `label` names the config, and includes the models when the selection mixes model sets."""
    with_models = several_model_sets(rows)
    column = GROUPINGS.get(by)
    groups = {}
    for r in rows:
        group = (r.get(column) or "untagged") if column else "all"
        groups.setdefault((r["swarm_size"], r["config"], model_set(r), group), []).append(r)
    summary = []
    def order(key):  # tiers read easy -> hard, everything else alphabetically
        size, config, models, group = key
        return size, config, models, TIERS.index(group) if group in TIERS else 0, str(group)

    for (size, config, models, group), runs in sorted(groups.items(), key=lambda kv: order(kv[0])):
        n, correct = len(runs), sum(r["correct"] for r in runs)
        low, high = wilson_interval(correct, n)
        swarm_runs = [r for r in runs if r["system"] == "swarm"]
        summary.append({
            "label": f"{config} · {models}" if with_models else config,
            "config": config, "models": models, "swarm_size": size, "group": group, "runs": n,
            "accuracy": correct / n, "accuracy_low": low, "accuracy_high": high,
            "avg_score": sum(r["score"] for r in runs) / n,
            "avg_tokens": sum(r["input_tokens"] + r["output_tokens"] for r in runs) / n,
            "avg_lead_tokens": mean(r.get("lead_tokens") for r in runs),
            "avg_worker_tokens": mean(r.get("worker_tokens") for r in runs),
            "avg_cost_usd": mean(r.get("cost_usd") for r in runs),
            "avg_seconds": sum(r["seconds"] for r in runs) / n,
            "avg_llm_calls": sum(r["llm_calls"] for r in runs) / n,
            "avg_subtasks": mean(r["n_subtasks"] for r in swarm_runs),
            "runs_with_errors": sum(bool(r["error"]) for r in runs),
        })
    return summary


def head_to_head(rows):
    """Per question, compare each swarm's mean score with the single agent from the same
    experiment: on how many questions is the swarm better, the same, or worse?"""
    with_models = several_model_sets(rows)
    scores = {}
    for r in rows:
        scores.setdefault((r["experiment_id"], r["system"], run_label(r, with_models), r["swarm_size"]), {}) \
              .setdefault(r["question_id"], []).append(r["score"])
    result = []
    for (experiment, system, label, size), by_question in sorted(scores.items(), key=lambda kv: kv[0][3]):
        if system != "swarm":
            continue
        baseline = next((q for (e, s, _, _), q in scores.items() if e == experiment and s == "single"), None)
        if not baseline:
            continue
        diffs = [sum(v) / len(v) - sum(baseline[q]) / len(baseline[q])
                 for q, v in by_question.items() if q in baseline]
        if not diffs:
            continue
        result.append({
            "label": label, "questions": len(diffs),
            "swarm_better": sum(d > 1e-9 for d in diffs), "same": sum(abs(d) <= 1e-9 for d in diffs),
            "swarm_worse": sum(d < -1e-9 for d in diffs), "mean_score_change": sum(diffs) / len(diffs),
        })
    return result


def format_summary(rows, by="type"):
    summary = summarize(rows, by)
    width = max([len(s["label"]) for s in summary] + [6])
    group_width = max([len(str(s["group"])) for s in summary] + [5])
    lines = [f"{'config':<{width}} {by or 'group':<{group_width}} {'runs':>4} {'accuracy':>8} {'95% CI':>9} {'score':>6} "
             f"{'tokens':>8} {'lead tok':>8} {'cost $':>8} {'secs':>6} {'calls':>5} {'errors':>6}"]
    for s in summary:
        cost = "?" if s["avg_cost_usd"] is None else f"{s['avg_cost_usd']:.4f}"
        lead = "?" if s["avg_lead_tokens"] is None else f"{s['avg_lead_tokens']:.0f}"
        interval = f"{s['accuracy_low'] * 100:.0f}-{s['accuracy_high'] * 100:.0f}%"
        lines.append(
            f"{s['label']:<{width}} {str(s['group']):<{group_width}} {s['runs']:>4} {s['accuracy']:>8.0%} "
            f"{interval:>9} {s['avg_score']:>6.2f} {s['avg_tokens']:>8.0f} {lead:>8} {cost:>8} "
            f"{s['avg_seconds']:>6.2f} {s['avg_llm_calls']:>5.1f} {s['runs_with_errors']:>6}")
    duels = head_to_head(rows)
    if duels:
        lines.append("\nPer question, swarm vs the single agent (mean score):")
        for d in duels:
            lines.append(f"  {d['label']:<{width}} better on {d['swarm_better']:>3}, same on {d['same']:>3}, "
                         f"worse on {d['swarm_worse']:>3} of {d['questions']}  (mean change {d['mean_score_change']:+.2f})")
    return "\n".join(lines)
