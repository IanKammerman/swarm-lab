"""Swarm Lab UI. Start with:  streamlit run app.py"""

import streamlit as st

from swarm_lab.ui import common, live, questions, results, setup, traces

st.set_page_config(page_title="Swarm Lab", page_icon="🐝", layout="wide")
st.html("<style>.block-container {max-width: 1240px; padding-top: 4rem;}</style>")

common.PAGES.update(
    setup=st.Page(setup.setup_page, title="Setup", icon=":material/tune:", url_path="setup", default=True),
    live=st.Page(live.live_page, title="Live run", icon=":material/play_circle:", url_path="live"),
    results=st.Page(results.results_page, title="Results", icon=":material/bar_chart:", url_path="results"),
    traces=st.Page(traces.trace_page, title="Trace inspector", icon=":material/search:", url_path="traces"),
    questions=st.Page(questions.questions_page, title="Questions", icon=":material/edit_note:",
                      url_path="questions"),
)
st.navigation(list(common.PAGES.values()), position="top").run()
