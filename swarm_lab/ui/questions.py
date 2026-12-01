"""Questions page: edit a question set in a table."""

import pandas as pd
import streamlit as st

import swarm_lab as lab

from .common import page_title, question_set_picker


def questions_page():
    page_title("Questions", "Changes apply after you save.")
    question_file = question_set_picker("edit_question_set")
    benchmark_questions = lab.load_questions(question_file)
    if any(q.get("evaluation") for q in benchmark_questions):
        st.info("Imported benchmark snapshots are read-only here to preserve source questions and answer keys.")
        st.dataframe([{"ID": q["id"], "Family": q.get("family"), "Task": q["task"],
                       "Scorer": q["evaluation"]["scorer"]} for q in benchmark_questions], hide_index=True)
        return
    st.caption("Edit any cell · add a row at the bottom · tick rows and press delete to remove them · "
               "separate expected keywords with commas · use `a|b` for alternatives")
    table = pd.DataFrame(
        [{"id": q["id"], "type": q["type"], "task": q["task"], "expected": ", ".join(q["expected"])}
         for q in lab.load_questions(question_file)],
        columns=["id", "type", "task", "expected"])
    edited = st.data_editor(table, num_rows="dynamic", hide_index=True, height=620,
                            key=f"editor_{question_file.name}", column_config={
        "id": st.column_config.TextColumn(required=True, width="small"),
        "type": st.column_config.SelectboxColumn(options=lab.QUESTION_TYPES, required=True, width="small"),
        "task": st.column_config.TextColumn(required=True, width="large"),
        "expected": st.column_config.TextColumn("expected keywords", required=True, width="medium"),
    })
    if st.button("Save questions", type="primary"):
        # Fields the table does not show (family, tier, documents...) are carried over by id.
        extras = {q["id"]: {k: q[k] for k in lab.QUESTION_EXTRAS if k in q}
                  for q in lab.load_questions(question_file)}
        questions = [{
            "id": str(r["id"] or "").strip(), "type": r["type"], "task": str(r["task"] or "").strip(),
            "expected": [kw.strip() for kw in str(r["expected"] or "").split(",") if kw.strip()],
            **extras.get(str(r["id"] or "").strip(), {}),
        } for r in edited.to_dict("records")]
        try:
            lab.save_questions(questions, question_file)
            st.success(f"Saved {len(questions)} questions to {question_file.name}.")
        except ValueError as exc:
            st.error(f"Not saved: {exc}")
