"""Trace inspector: read what each agent said, next to the single-agent answer."""

import streamlit as st

import swarm_lab as lab

from .common import COMPACT_ABOVE, experiment_picker, keyword_badges, page_title, run_table


def render_workers(workers, name):
    for i, w in enumerate(workers, 1):
        with st.expander(f"{name} {i}: {w['subtask'][:80]}", expanded=len(workers) <= COMPACT_ABOVE):
            if w.get("documents"):
                st.caption("Read documents: " + ", ".join(w["documents"]))
            st.caption(f"{w['input_tokens']} in / {w['output_tokens']} out tokens · {w['seconds']}s")
            if w["error"]:
                st.error(w["error"])
            st.write(w["output"] or "_no output_")


def render_trace(row):
    st.markdown(keyword_badges(row["found"], row["missed"]))
    st.caption(f"score {row['score']:.2f} · {row['input_tokens']} in / {row['output_tokens']} out tokens · "
               f"{row['llm_calls']} calls · {row['seconds']:.2f}s · {row['lead_model']}"
               + (f" + {row['worker_model']}" if row["worker_model"] else ""))
    if row["error"]:
        st.error(row["error"])
    trace = row["trace"] or {}
    if trace.get("evaluation"):
        with st.expander("Benchmark scoring and source"):
            st.json({"evaluation": trace["evaluation"], "grading": trace.get("grading")})
    if trace.get("system") == "swarm":
        st.markdown(f"**Plan** · {len(trace['subtasks'])} of max {trace['max_subtasks']} subtasks")
        with st.expander("Raw planner output"):
            st.code(trace["plan_raw"] or "(empty)", language=None, wrap_lines=True)
        render_workers(trace["workers"], "Worker")
        followup = trace.get("followup")
        if followup:
            st.markdown(f"**Second round** · {len(followup['subtasks'])} follow-up subtasks")
            with st.expander("Raw follow-up plan"):
                st.code(followup["plan_raw"] or "(empty)", language=None, wrap_lines=True)
            render_workers(followup["workers"], "Follow-up")
        st.markdown("**Synthesis (final answer)**")
    else:
        st.markdown("**Answer**")
    st.write(row["answer"] or "_no answer_")


def trace_page():
    page_title("Trace inspector", "Read what each agent actually said, next to the single-agent answer.")
    ids = experiment_picker("trace_experiment", multiple=False)
    if not ids:
        return
    rows = lab.load_runs(ids)
    a, b, c = st.columns(3)
    question = a.selectbox("Question", ["all"] + sorted({r["question_id"] for r in rows}))
    config = b.selectbox("Config", ["all"] + sorted({r["config"] for r in rows}))
    outcome = c.selectbox("Outcome", ["all", "correct", "incorrect", "has error"])
    shown = [r for r in rows
             if question in ("all", r["question_id"]) and config in ("all", r["config"])
             and (outcome == "all" or (outcome == "correct" and r["correct"])
                  or (outcome == "incorrect" and not r["correct"])
                  or (outcome == "has error" and r["error"]))]
    if not shown:
        st.info("No runs match these filters.")
        return
    st.caption(f"{len(shown)} runs. Click a row to inspect it.")
    picked = st.dataframe(run_table(shown), hide_index=True, height=250, on_select="rerun",
                          selection_mode="single-row", key=f"runs_{ids[0]}_{question}_{config}_{outcome}")
    row = shown[picked.selection.rows[0]] if picked.selection.rows else shown[0]

    st.subheader(f"Run {row['id']} · {row['question_id']} · {row['config']} · trial {row['trial']}")
    st.markdown(f"> {row['task']}")
    baselines = [r for r in rows if r["system"] == "single" and r["question_id"] == row["question_id"]]
    baseline = next((r for r in baselines if r["trial"] == row["trial"]), baselines[0] if baselines else None)

    left, right = st.columns(2)
    with left.container(border=True):
        st.markdown(f"**This run · {row['config']}**")
        render_trace(row)
    with right.container(border=True):
        st.markdown("**Single-agent baseline**")
        if row["system"] == "single":
            st.caption("This run is the single-agent baseline. Pick a swarm run to compare.")
        elif baseline is None:
            st.caption("This experiment has no single-agent run for this question.")
        else:
            st.caption(f"Run {baseline['id']} · trial {baseline['trial']}")
            render_trace(baseline)
