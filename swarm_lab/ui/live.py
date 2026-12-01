"""Live run page: watch the plan, the workers and the synthesis as they happen."""

import pandas as pd
import streamlit as st

from .common import COMPACT_ABOVE, PAGES, WORKER_STATUS, keyword_badges, page_title, run_table


def render_swarm_view(view):
    q = view["question"]
    st.markdown(f"**{view['config']}** · `{q['id']}` · {q['type']} · trial {view['trial']}")
    st.caption(q["task"])
    if view["subtasks"] is None:
        st.markdown(":blue-badge[1 · Plan] the lead is splitting the task…")
        return

    workers = view["workers"]
    first = [w for w in workers if not w.get("followup")]
    finished = sum(w["status"] in ("done", "failed") for w in workers)
    st.markdown(f":green-badge[1 · Plan] {len(first)} subtask{'s' if len(first) > 1 else ''}")
    if len(first) <= COMPACT_ABOVE:
        st.markdown("\n".join(f"{i}. {s}" for i, s in enumerate(view["subtasks"], 1)))

    badge = "green-badge" if finished == len(workers) else "blue-badge"
    followups = view.get("followups")
    extra = "" if followups is None else f" · second round: {followups} follow-up subtask{'' if followups == 1 else 's'}"
    st.markdown(f":{badge}[2 · Workers] {finished} of {len(workers)} finished{extra}")
    if len(workers) > COMPACT_ABOVE:
        st.dataframe(pd.DataFrame([{"Worker": i, "Round": 2 if w.get("followup") else 1, "Status": w["status"],
                                    "Subtask": w["subtask"], "Output": w["output"]}
                                   for i, w in enumerate(workers, 1)]), hide_index=True, height=320)
    else:
        for start in range(0, len(workers), 4):
            for col, (i, w) in zip(st.columns(4), list(enumerate(workers))[start:start + 4]):
                with col.container(border=True):
                    name = f"Follow-up {i + 1 - len(first)}" if w.get("followup") else f"Worker {i + 1}"
                    st.markdown(f"**{name}** {WORKER_STATUS[w['status']]}")
                    st.caption(w["output"] or "…")

    if view["synthesis"] is None:
        st.markdown(":gray-badge[3 · Synthesis] waiting for workers…")
        return
    st.markdown(":green-badge[3 · Synthesis]")
    st.write(view["synthesis"])
    if view["row"]:
        st.markdown(keyword_badges(view["row"]["found"], view["row"]["missed"]))


def live_page():
    page_title("Live run", "Progress of the experiment started in this browser session.")
    job = st.session_state.get("job")
    if job is None:
        st.info("Nothing is running. Start an experiment from Setup.")
        return
    polling = not job.finished

    @st.fragment(run_every=0.5 if polling else None)
    def view():
        if job.fatal:
            st.error(f"Experiment stopped: {job.fatal}")
        done = job.completed
        state = "Finished" if job.finished else "Stopping…" if job.stop.is_set() else "Running"
        st.progress(job.done / job.total if job.total else 0.0,
                    text=f"**{state}** · `{job.experiment_id or 'starting'}`")
        a, b, c, d, e = st.columns(5, vertical_alignment="center")
        a.metric("Runs", f"{job.done} / {job.total}")
        b.metric("Accuracy so far", f"{sum(r['correct'] for r in done) / len(done):.0%}" if done else "–")
        c.metric("Tokens used", f"{sum(r['input_tokens'] + r['output_tokens'] for r in done):,}")
        d.metric("Runs with errors", sum(bool(r["error"]) for r in done),
                 help="A failed LLM call is logged and the experiment continues.")
        if not job.finished:
            e.button("Stop", on_click=job.stop.set, disabled=job.stop.is_set(),
                     help="Stops after the current run.", use_container_width=True)

        st.subheader("Latest swarm run")
        if job.cfg.parallel_runs > 1:
            st.caption(f"{job.cfg.parallel_runs} runs are executing at once, so step-by-step detail is "
                       "off. Open finished runs in the Trace inspector.")
        elif job.swarm_view:
            with st.container(border=True):
                render_swarm_view(job.swarm_view)
        else:
            st.caption("No swarm run yet.")

        st.subheader("Completed runs")
        if done:
            st.dataframe(run_table(reversed(done)), hide_index=True, height=280)
        if job.finished and polling:
            st.rerun()

    view()
    if job.finished:
        a, b, _ = st.columns([1, 1, 3])
        a.page_link(PAGES["results"], label="See results →")
        b.page_link(PAGES["traces"], label="Inspect traces →")
