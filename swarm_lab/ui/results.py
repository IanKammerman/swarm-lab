"""Results page: accuracy, cost and time per config, with breakdowns and charts."""

import altair as alt
import pandas as pd
import streamlit as st

import swarm_lab as lab

from .common import SERIES_COLORS, experiment_picker, page_title, run_table


def money(value):
    return "unknown" if value is None else f"${value:,.4f}"


def headline_metrics(rows):
    """Each model working alone, next to the most accurate swarm (cheapest on ties)."""
    overall = lab.summarize(rows, by=None)
    singles = sorted((s for s in overall if s["config"] == "single"), key=lambda s: -s["accuracy"])
    swarms = [s for s in overall if s["config"] != "single"]
    priced = any((s["avg_cost_usd"] or 0) > 0 for s in overall)

    def spend(s):
        return f"{money(s['avg_cost_usd'])} per run" if priced else f"{s['avg_tokens']:,.0f} tokens per run"

    cols = iter(st.columns(4))
    for s in singles[:2]:
        next(cols).metric(f"Alone · {s['models']}", f"{s['accuracy']:.0%}", spend(s),
                          delta_color="off", delta_arrow="off", border=True)
    if not swarms:
        return
    best = min(swarms, key=lambda s: (-s["accuracy"], s["avg_cost_usd"] or 0, s["avg_tokens"]))
    baseline = singles[0] if singles else None
    gap = f"{(best['accuracy'] - baseline['accuracy']) * 100:+.0f} pts vs best alone" if baseline else None
    next(cols).metric(f"Best swarm · {best['label']}", f"{best['accuracy']:.0%}", gap, border=True)
    if baseline:
        if priced and baseline["avg_cost_usd"] and best["avg_cost_usd"] is not None:
            ratio, unit = best["avg_cost_usd"] / baseline["avg_cost_usd"], "Cost"
            detail = f"{money(best['avg_cost_usd'])} vs {money(baseline['avg_cost_usd'])} per run"
        else:
            ratio, unit = best["avg_tokens"] / baseline["avg_tokens"], "Tokens"
            detail = f"{best['avg_tokens']:,.0f} vs {baseline['avg_tokens']:,.0f} per run"
        next(cols, st).metric(f"{unit}, best swarm vs best alone", f"{ratio:.1f}×", detail,
                              delta_color="off", delta_arrow="off", border=True)


COST_MEASURES = {
    "Tokens": ("avg_tokens", "Average tokens per run (input + output)", ",.0f"),
    "Dollars": ("avg_cost_usd", "Average cost per run (US dollars)", "$.4f"),
    "Lead tokens": ("avg_lead_tokens", "Average lead (or single-agent) tokens per run", ",.0f"),
}


def accuracy_charts(summary, by, several_models):
    """Two charts. Colour shows the breakdown group when there is one, otherwise the models."""
    theme = getattr(getattr(st.context, "theme", None), "type", None) or "light"
    if by:
        known = lab.QUESTION_TYPES if by == "type" else lab.TIERS
        domain = [g for g in known if g in set(summary["group"])] or sorted(set(summary["group"]))
        color = alt.Color("group:N", title=None, legend=alt.Legend(orient="top"),
                          scale=alt.Scale(domain=domain, range=SERIES_COLORS[theme]))
    else:
        field = "models:N" if several_models else alt.value(SERIES_COLORS[theme][0])
        color = (alt.Color(field, title=None, legend=alt.Legend(orient="top", labelLimit=320, columns=2),
                           scale=alt.Scale(range=SERIES_COLORS[theme])) if several_models else field)
    # With several model sets and a breakdown, colour is taken, so models get dash and shape.
    extra = ({"strokeDash": alt.StrokeDash("models:N", title=None, legend=alt.Legend(orient="bottom", labelLimit=320)),
              "shape": alt.Shape("models:N", title=None, legend=None)} if by and several_models else {})
    accuracy = alt.Y("accuracy:Q", title="Accuracy", scale=alt.Scale(domain=[0, 1.08]),
                     axis=alt.Axis(format="%", values=[0, 0.25, 0.5, 0.75, 1]))
    tooltip = [alt.Tooltip("config:N"), alt.Tooltip("models:N"), alt.Tooltip("group:N"),
               alt.Tooltip("accuracy:Q", format=".0%"), alt.Tooltip("accuracy_low:Q", format=".0%", title="95% CI low"),
               alt.Tooltip("accuracy_high:Q", format=".0%", title="95% CI high"),
               alt.Tooltip("avg_tokens:Q", format=",.0f"), alt.Tooltip("avg_lead_tokens:Q", format=",.0f"),
               alt.Tooltip("avg_cost_usd:Q", format="$.4f"), alt.Tooltip("avg_seconds:Q", format=".2f"),
               alt.Tooltip("runs:Q")]
    order = list(summary.sort_values("swarm_size")["config"].unique())
    line_group = alt.Detail("models:N" if several_models else "group:N")

    by_size = alt.Chart(summary).encode(
        x=alt.X("config:N", sort=order, title=None, axis=alt.Axis(labelAngle=0)),
        y=accuracy, color=color, detail=line_group, tooltip=tooltip, **extra)
    whiskers = alt.Chart(summary).mark_rule(strokeWidth=1.5, opacity=0.45).encode(
        x=alt.X("config:N", sort=order), y="accuracy_low:Q", y2="accuracy_high:Q", color=color, tooltip=tooltip)

    left, right = st.columns(2)
    with left.container(border=True):
        st.markdown("**Accuracy by swarm size**")
        chart = by_size.mark_line(strokeWidth=2) + by_size.mark_point(size=90, filled=True)
        if not (by and several_models):  # whiskers from several series would overlap unreadably
            chart = whiskers + chart
        st.altair_chart(chart.properties(height=320))
        st.caption("Whiskers show the 95% confidence interval. Overlapping whiskers mean the gap may be noise.")
    with right.container(border=True):
        a, b = st.columns([2, 3], vertical_alignment="center")
        a.markdown("**Accuracy against cost**")
        priced = (summary["avg_cost_usd"].fillna(0) > 0).any()
        measure = b.segmented_control("Cost measure", list(COST_MEASURES), required=True,
                                      default="Dollars" if priced else "Tokens",
                                      label_visibility="collapsed")
        field, title, number_format = COST_MEASURES[measure]
        data = summary.dropna(subset=[field])
        if data.empty:
            st.caption("These runs were saved before this measure was recorded.")
            return
        by_cost = alt.Chart(data).encode(
            x=alt.X(f"{field}:Q", title=title, axis=alt.Axis(grid=False, format=number_format)),
            y=accuracy, color=color, detail=line_group, tooltip=tooltip, **extra)
        chart = by_cost.mark_line(strokeWidth=2, opacity=0.45).encode(order="swarm_size:Q") \
            + by_cost.mark_point(size=90, filled=True)
        if not extra:  # with models on dash and shape there are too many points to label
            chart += by_cost.mark_text(dy=-13, fontSize=11).encode(text="config:N", color=alt.value("gray"))
        st.altair_chart(chart.properties(height=320))


def difficulty_chart(rows):
    """Accuracy per difficulty tier, one panel per question type, one line per config."""
    tagged = [r for r in rows if r.get("question_tier")]
    if not tagged:
        return
    theme = getattr(getattr(st.context, "theme", None), "type", None) or "light"
    points = []
    for qtype in [t for t in lab.QUESTION_TYPES if any(r["question_type"] == t for r in tagged)]:
        for s in lab.summarize([r for r in tagged if r["question_type"] == qtype], by="tier"):
            points.append({**s, "type": qtype})
    data = pd.DataFrame(points)
    labels = list(data.sort_values(["swarm_size", "label"])["label"].unique())
    if len(labels) > 8:
        st.caption("Too many configs selected to draw the difficulty chart; pick fewer experiments.")
        return
    palette = SERIES_COLORS[theme] + ["#e87ba4", "#008300", "#6250d6", "#e34948"]
    chart = alt.Chart(data).encode(
        x=alt.X("group:N", sort=lab.TIERS, title=None, axis=alt.Axis(labelAngle=0)),
        y=alt.Y("accuracy:Q", title="Accuracy", scale=alt.Scale(domain=[0, 1.05]), axis=alt.Axis(format="%")),
        color=alt.Color("label:N", title=None, sort=labels, scale=alt.Scale(domain=labels, range=palette),
                        legend=alt.Legend(orient="top", labelLimit=320)),
        tooltip=[alt.Tooltip("label:N", title="config"), alt.Tooltip("type:N"), alt.Tooltip("group:N", title="tier"),
                 alt.Tooltip("accuracy:Q", format=".0%"), alt.Tooltip("runs:Q")])
    with st.container(border=True):
        st.markdown("**Accuracy by difficulty**")
        st.caption("Harder means more items, steps or problems in one question. Look for where the lines cross.")
        st.altair_chart((chart.mark_line(strokeWidth=2) + chart.mark_point(size=70, filled=True))
                        .properties(height=220, width=230).facet(column=alt.Column("type:N", title=None, sort=lab.QUESTION_TYPES)),
                        use_container_width=False)


def family_table(rows):
    """Accuracy per task family and config: too many groups for a chart, so a grid."""
    summary = pd.DataFrame(lab.summarize(rows, by="family"))
    order = list(summary.sort_values(["swarm_size", "label"])["label"].unique())
    grid = summary.pivot_table(index="group", columns="label", values="accuracy")[order]
    grid.insert(0, "Runs per config", summary.groupby("group")["runs"].max())
    grid = grid.reset_index().rename(columns={"group": "Family"})
    st.dataframe(grid, hide_index=True, height=min(660, 38 * (len(grid) + 1) + 4), column_config={
        label: st.column_config.ProgressColumn(format="percent", min_value=0, max_value=1) for label in order})


def results_page():
    page_title("Results", "Accuracy, cost, and time per config. Select several experiments to compare models.")
    ids = experiment_picker("results_experiments")
    if not ids:
        return
    rows = lab.load_runs(ids)
    if {r["provider"] for r in rows} == {"mock"}:
        st.warning("Mock data: these numbers are generated, not measured.", icon="⚠️")
    headline_metrics(rows)

    options = {"Overall": None, "By type": "type", "By difficulty": "tier", "By family": "family"}
    if not any(r.get("question_tier") for r in rows):
        options = {"Overall": None, "By type": "type"}
    several_models = lab.several_model_sets(rows)
    choice = st.segmented_control("Break down", list(options), required=True,
                                  default="Overall" if several_models else "By type",
                                  key=f"breakdown_{several_models}_{len(options)}", label_visibility="collapsed")
    by = options[choice]

    if by == "family":
        st.subheader("Accuracy by task family")
        family_table(rows)
    else:
        accuracy_charts(pd.DataFrame(lab.summarize(rows, by=by)), by, several_models)
    difficulty_chart(rows)

    duels = lab.head_to_head(rows)
    if duels:
        st.subheader("Question by question, against the single agent")
        st.caption("Each question's average score for the swarm, compared with the single agent in the same "
                   "experiment. This shows whether an accuracy gap comes from many questions or a few.")
        st.dataframe(pd.DataFrame(duels).rename(columns={
            "label": "Swarm", "questions": "Questions", "swarm_better": "Swarm better", "same": "Same",
            "swarm_worse": "Swarm worse", "mean_score_change": "Mean score change"}), hide_index=True,
            column_config={"Mean score change": st.column_config.NumberColumn(format="%+.3f")})

    st.subheader("All numbers")
    summary = pd.DataFrame(lab.summarize(rows, by=by))
    table = summary.drop(columns=["swarm_size", "label"]).rename(columns={
        "config": "Config", "models": "Models", "group": choice.replace("By ", "").capitalize(), "runs": "Runs",
        "accuracy": "Accuracy", "accuracy_low": "CI low", "accuracy_high": "CI high",
        "avg_score": "Avg score", "avg_tokens": "Avg tokens", "avg_lead_tokens": "Lead tokens",
        "avg_worker_tokens": "Worker tokens", "avg_cost_usd": "Avg cost $", "avg_seconds": "Avg seconds",
        "avg_llm_calls": "Avg LLM calls", "avg_subtasks": "Avg subtasks", "runs_with_errors": "Runs with errors"})
    percent = st.column_config.NumberColumn(format="percent")
    st.dataframe(table, hide_index=True, column_config={
        "Accuracy": st.column_config.ProgressColumn(format="percent", min_value=0, max_value=1),
        "CI low": percent, "CI high": percent,
        "Avg score": st.column_config.NumberColumn(format="%.2f"),
        "Avg tokens": st.column_config.NumberColumn(format="%.0f"),
        "Lead tokens": st.column_config.NumberColumn(format="%.0f", help="Planner and synthesizer tokens, or the single agent's."),
        "Worker tokens": st.column_config.NumberColumn(format="%.0f"),
        "Avg cost $": st.column_config.NumberColumn(format="%.4f", help="From the PRICES table in swarm_lab/config.py. Local models count as free."),
        "Avg seconds": st.column_config.NumberColumn(format="%.2f"),
        "Avg LLM calls": st.column_config.NumberColumn(format="%.1f"),
        "Avg subtasks": st.column_config.NumberColumn(format="%.1f", help="How many subtasks the lead actually created."),
    })
    st.caption("Accuracy = share of fully correct runs · CI = 95% confidence interval · "
               "Score uses each question set's grader: keyword recall for custom sets; "
               "accuracy, answer F1, recall, or task-specific credit for public benchmarks. "
               "Compare scores within the same benchmark.")
    st.download_button("Download runs as CSV", run_table(rows).to_csv(index=False), "runs.csv")
