"""Setup page: choose models, swarm sizes and questions, then start a run."""

import os
import shutil

import pandas as pd
import streamlit as st

import swarm_lab as lab

from .common import (
    API_KEY_ENV,
    KNOWN_MODELS,
    PAGES,
    PROVIDERS,
    ROLES,
    Job,
    job_running,
    page_title,
    question_set_picker,
)


def provider_status(name):
    """Show whether a provider is usable; return its model choices (empty means free text)."""
    env_var = API_KEY_ENV.get(name)
    if name == "mock":
        st.caption("**mock** returns fake answers offline. Its accuracy numbers are meaningless.")
    elif name in ("ollama", "tenstorrent"):
        url = lab.OLLAMA_URL if name == "ollama" else lab.TENSTORRENT_URL
        try:
            found = lab.list_local_models(name)
            st.caption(f"**{name}** at `{url}` · serving {', '.join(found) or 'no models'}")
            return found
        except Exception:
            hint = ("Start it with `ollama serve`, or set `OLLAMA_BASE_URL`." if name == "ollama" else
                    "Check the server is running and the SSH session with `-L 8000:localhost:8000` is open.")
            st.warning(f"**{name}**: nothing is reachable at `{url}`. {hint}")
    elif name == "claude-code":
        if shutil.which("claude"):
            st.caption("**claude-code** calls Claude through the `claude` command on this machine, using "
                       "its existing login. No API key needed; it draws on that login's usage.")
        else:
            st.warning("**claude-code**: the `claude` command was not found on this machine.")
    elif name == "openai" and os.environ.get("OPENAI_BASE_URL"):
        st.caption(f"**openai** requests go to `{os.environ['OPENAI_BASE_URL']}`, not to OpenAI.")
    elif not os.environ.get(env_var):
        st.warning(f"**{name}**: `{env_var}` is not set where this app is running. Calls will fail.")
    return KNOWN_MODELS.get(name, [])


def setup_page():
    page_title("Setup", "Choose what to compare, then run it.")
    form, summary = st.columns([2, 1], gap="large")

    with form:
        with st.container(border=True):
            st.subheader("Models")
            provider = st.segmented_control("Provider", PROVIDERS, default="mock", required=True)
            st.caption("Each role starts on the provider above. Change any of them below, for example "
                       "`claude-code` as lead with `tenstorrent` workers.")
            roles = {}
            for col, (role, label, tip) in zip(st.columns(3), ROLES):
                roles[role] = col.selectbox(f"{label} provider", PROVIDERS, index=PROVIDERS.index(provider),
                                            key=f"{role}_provider_{provider}")
            choices = {name: provider_status(name) for name in dict.fromkeys(roles.values())}
            models = {}
            for col, (role, label, tip) in zip(st.columns(3), ROLES):
                name = roles[role]
                default = lab.DEFAULT_MODELS[name]["worker" if role == "worker" else "lead"]
                if choices[name]:
                    options = choices[name]
                    index = options.index(default) if default in options else 0
                    models[role] = col.selectbox(label, options, index=index, key=f"{role}_pick_{name}",
                                                 help=tip, accept_new_options=name in KNOWN_MODELS)
                else:
                    models[role] = col.text_input(label, default, key=f"{role}_{name}", help=tip)
            lead, worker, single = models["lead"], models["worker"], models["single"]
            local_max_tokens = lab.LOCAL_MAX_OUTPUT_TOKENS
            if any(name in {"tenstorrent", "ollama"} for name in roles.values()):
                local_max_tokens = st.number_input(
                    "Local model output limit (tokens)", min_value=256, max_value=131072,
                    value=16384, step=1024,
                    help="Maximum output per local-model call, including reasoning. "
                         "Raise this if answers are cut off. Higher limits can make runs longer; "
                         "input plus output must fit the model's context window.")

        with st.container(border=True):
            st.subheader("Swarm")
            a, b = st.columns([2, 1])
            sizes = a.pills("Swarm sizes to test", [1, 2, 3, 4, 6, 8, 12, 16, 32, 64, 128], default=[2, 4, 8],
                            selection_mode="multi", help="Maximum number of subtasks the lead may create.")
            trials = b.number_input("Trials per config", min_value=1, max_value=50, value=1,
                                    help="Outputs vary. Use 3 or more for real conclusions.")
            a, b = st.columns([2, 1], vertical_alignment="bottom")
            include_single = a.checkbox("Include the single-agent baseline", value=True)
            parallel_runs = b.number_input(
                "Runs at once", min_value=1, max_value=16, value=1,
                help="More than 1 finishes sooner, but runs share the hardware so per-run timings "
                     "are less reliable, and the live view shows progress only.")
            a, b = st.columns([2, 1], vertical_alignment="bottom")
            second_round = a.checkbox(
                "Second round: the lead may send follow-up subtasks", value=False,
                help="After reading the first reports, the lead may give fresh workers follow-up subtasks "
                     "before it writes the final answer. These configs are labelled with -r2.")
            structured_reports = a.checkbox(
                "Structured reports: workers reply with JSON facts", value=False,
                help="Each fact carries a supporting quote and a confidence, so less is lost in the summary. "
                     "These configs are labelled with -sr.")
            worker_parallel = b.number_input(
                "Workers at once", min_value=1, max_value=128, value=16,
                help="Worker calls in flight at once inside one swarm. Match what the worker server can "
                     "batch; a larger swarm works through its subtasks in waves of this size.")

        with st.container(border=True):
            st.subheader("Questions")
            question_file = question_set_picker("setup_question_set")
            questions = lab.load_questions(question_file)
            if any(q.get("evaluation") for q in questions):
                st.info("Public benchmark subset: uses benchmark-specific scoring. Pilot is for tuning; "
                        "holdout is for the final comparison. These are Swarm Lab adaptations, not leaderboard runs.")
            types = st.pills("Types", lab.QUESTION_TYPES, default=lab.QUESTION_TYPES,
                             selection_mode="multi", label_visibility="collapsed")
            a, b = st.columns([2, 1], vertical_alignment="center")
            tagged = any(q.get("tier") for q in questions)
            tiers = (a.pills("Difficulty", lab.TIERS, default=lab.TIERS, selection_mode="multi",
                             label_visibility="collapsed") if tagged else lab.TIERS)
            core_only = tagged and b.toggle("Core subset only", help="A smaller representative subset: the "
                                            "smallest and largest task of each family. Cheaper on paid models.")
            pool = [q for q in questions if q["type"] in types
                    and (not tagged or q.get("tier") in tiers) and (not core_only or q.get("core"))]
            table = pd.DataFrame(
                [{"Run": True, "ID": q["id"], "Type": q["type"], "Tier": q.get("tier", ""), "Task": q["task"]}
                 for q in pool], columns=["Run", "ID", "Type", "Tier", "Task"])
            picked = st.data_editor(
                table, hide_index=True, height=320, disabled=["ID", "Type", "Tier", "Task"],
                key=f"pick_{question_file.name}_{'-'.join(types)}_{'-'.join(tiers)}_{core_only}_{len(pool)}",
                column_config={"Run": st.column_config.CheckboxColumn(width="small"),
                               "ID": st.column_config.TextColumn(width="medium"),
                               "Type": st.column_config.TextColumn(width="small"),
                               "Tier": st.column_config.TextColumn(width="small"),
                               "Task": st.column_config.TextColumn(width="large")})
            chosen = set(picked[picked["Run"]]["ID"])
            selected = [q for q in pool if q["id"] in chosen]

    cfg = lab.ExperimentConfig(
        provider=provider, lead_model=lead, worker_model=worker, single_model=single,
        lead_provider=roles["lead"], worker_provider=roles["worker"], single_provider=roles["single"],
        swarm_sizes=sorted(sizes), trials=int(trials), include_single=include_single,
        parallel_runs=int(parallel_runs), second_round=second_round, worker_parallel=int(worker_parallel),
        structured_reports=structured_reports, local_max_output_tokens=int(local_max_tokens))
    runs = len(cfg.systems()) * len(selected) * cfg.trials

    with summary, st.container(border=True):
        st.subheader("This experiment")
        configs = ", ".join(lab.config_label(system, size, cfg.second_round, cfg.structured_reports)
                            for system, size in cfg.systems()) or "none"
        st.markdown(f"**{len(selected)}** questions × **{len(cfg.systems())}** configs × "
                    f"**{cfg.trials}** trial{'s' if cfg.trials > 1 else ''}")
        st.caption(f"Configs: {configs}")
        a, b = st.columns(2)
        a.metric("Runs", runs)
        b.metric("LLM calls", f"≤ {lab.estimate_llm_calls(cfg, len(selected))}",
                 help="Upper bound. A swarm of size N makes 1 planning call, up to N worker calls, "
                      "and 1 synthesis call. A second round adds 1 call and up to N more worker calls.")
        cfg.name = st.text_input("Label (optional)", placeholder="e.g. size-sweep").strip()
        if job_running():
            st.info("An experiment is already running.")
        if st.button("Run experiment", type="primary", use_container_width=True,
                     disabled=runs == 0 or job_running()):
            st.session_state.job = Job(cfg, selected)
            st.switch_page(PAGES["live"])
