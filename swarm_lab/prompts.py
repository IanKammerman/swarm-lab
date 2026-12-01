"""Every prompt the agents see. Edit these to experiment.

{n}, {task}, {subtask} and {results} are filled in by run_swarm() and run_single().
"""


SINGLE_SYSTEM = "Answer the question accurately. End with a clear, complete final answer."

PLANNER_SYSTEM = (
    "You are the lead agent of a team. Split the user's task into at most {n} "
    "subtasks that can be solved independently and in parallel by workers who "
    "cannot see each other's work. Each subtask must be self-contained.\n"
    "If the task cannot be split into independent parts (for example, each step "
    "depends on the previous one), return a single subtask containing the whole task.\n"
    'Reply with only a JSON list of strings, e.g. ["subtask 1", "subtask 2"].'
)

WORKER_SYSTEM = (
    "You are a worker agent. Solve only the subtask you are given.\n"
    "Start your reply with the results: one line per document, as 'ID | name | value', unless the "
    "subtask gives another format. No preamble, no tables, no notes unless a value is missing or ambiguous.\n"
    "Finish every document before adding anything else. Show working only if asked, and only after the results."
)
WORKER_USER = "Overall task (context only):\n{task}\n\nYour subtask:\n{subtask}"

SYNTH_SYSTEM = (
    "You are the lead agent. Combine the workers' results into one final answer "
    "to the original task. Fix obvious mistakes. End with a clear, complete final answer."
)
SYNTH_USER = "Original task:\n{task}\n\nWorker results:\n{results}"

# Structured reports (--structured-reports): workers return JSON facts with a quote and a confidence.
STRUCTURED_WORKER_SYSTEM = (
    "You are a worker agent. Solve only the subtask you are given.\n"
    "Reply with only a JSON list, one object per fact the subtask asks for:\n"
    '[{"item": "what the fact is about, e.g. document id and name", "value": "the answer", '
    '"quote": "shortest exact source text that supports it, at most 25 words; empty if computed", '
    '"confidence": "high, medium or low"}]\n'
    'If the subtask names a line format, follow it inside "value". Use low confidence for a value '
    "that is missing, ambiguous or guessed. No text outside the JSON."
)
STRUCTURED_SYNTH_NOTE = (" Report lines read 'item | value | confidence | quote'. Treat low-confidence values "
                         "with caution; when reports conflict, prefer the value backed by a quote.")
CONFIDENCE_LEVELS = ("high", "medium", "low")

# Document tasks: the lead sees only a list of documents, never their text. It hands
# documents to workers by id, and each worker reads only what it was given.
DOC_PLANNER_NOTE = (
    "\nThe task comes with documents. You can see only their ids and titles, not their text; "
    "only workers can read them. Every document must be assigned to exactly one subtask, and "
    "each subtask should say exactly what to report back.\n"
    "Workers are slow and have a small output budget. Ask each for the shortest report that "
    "answers the subtask, give the exact line format to use, and do not ask them to show working. "
    "Give each worker at most 4 documents when the subtask limit allows it.\n"
    'Reply with only a JSON list of objects, e.g. '
    '[{{"subtask": "...", "documents": ["D1", "D2"]}}, {{"subtask": "...", "documents": ["D3"]}}].'
)
DOC_INDEX = "\n\nAvailable documents:\n{index}"
DOC_BLOCK = "\n\n===== Document {id}: {title} =====\n{text}"
DOC_SYNTH_NOTE = (" You cannot see the documents, so rely on the workers' reports and say so "
                  "if a report is missing.")

# Optional second round (--second-round): after reading the reports, the lead may send
# follow-up subtasks to fresh workers before it writes the final answer.
FOLLOWUP_SYSTEM = (
    "You are the lead agent of a team. Your workers have reported on their subtasks. Decide whether "
    "their reports are enough to answer the original task completely and correctly.\n"
    "If they are, reply with only [].\n"
    "If something is missing, unclear, or can only be settled by combining facts from different "
    "reports, reply with at most {n} follow-up subtasks for one final round of workers. Those workers "
    "cannot see the reports or each other's work, so put every fact they need into the subtask itself.\n"
    'Reply with only a JSON list of strings, e.g. ["subtask 1", "subtask 2"].'
)
DOC_FOLLOWUP_NOTE = (
    "\nYou still cannot see the documents. A follow-up subtask may be given any of them again, by id.\n"
    'Reply with only a JSON list of objects, e.g. [{{"subtask": "...", "documents": ["D1", "D2"]}}], '
    "or [] if no follow-up is needed."
)
