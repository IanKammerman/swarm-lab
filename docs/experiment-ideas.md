# Five next experiments

1. **Swarm size sweep.** Sizes 1, 2, 4, 8, 16 on both parallel and sequential questions. Look for where accuracy flattens while tokens keep climbing, and whether sequential questions get worse as the lead is pushed to split them.
2. **Model mix.** Hold size fixed and vary the models: strong lead + cheap workers, all cheap, all strong. Is a cheap swarm ever better than one strong single agent per token spent?
3. **Critic agent.** After synthesis, add one call in `run_swarm()` that reviews the answer against the worker results and may revise it. Measure the accuracy gain against the extra call.
4. **Majority voting.** Give every worker the whole task instead of a subtask and have the lead pick the most common answer. Compare splitting against voting at equal token budgets.
5. **Workers with web search.** Give workers a search tool (both SDKs offer one) and add questions that need fresh or obscure facts. This is where parallel workers should help most.

Experiments 3 and 4 are changes to `run_swarm()` in [`swarm_lab/swarm.py`](../swarm_lab/swarm.py). If you try one, a pull request with the result is welcome.
