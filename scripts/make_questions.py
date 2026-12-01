"""Generate question sets with code-checked answers.

Computed answers are derived here, then re-derived from the task text by an
independent checker. Fact answers come from the two tables below.

    python scripts/make_questions.py                # the document grid -> questions/questions_v3.jsonl
    python scripts/make_questions.py --suite full   # retired short sets, rebuilt on request: full, hard, docs
    python scripts/make_questions.py --seed 7       # a different draw

Full-suite questions carry three extra fields used for analysis:
  family  what kind of task it is (e.g. "products-2x2", "arithmetic-chain")
  size    how big it is (number of items, steps, or problems)
  tier    easy / medium / hard, by size within the family
  core    true for a representative subset that is cheap to run on paid models
"""

import argparse
import json
import math
import random
import re
from datetime import date, timedelta
from pathlib import Path

from swarm_lab.config import QUESTIONS_DIR

OUTPUTS = {suite: QUESTIONS_DIR / f"questions_{suite}.jsonl" for suite in ("full", "hard", "docs", "v3")}
TIERS = ["easy", "medium", "hard"]
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August",
          "September", "October", "November", "December"]
# Distinct letters patterns are not required, but no palindromes and no word that reverses to a word.
WORDS = ["planet", "garden", "silver", "window", "market", "bridge", "candle", "forest", "harbor",
         "jungle", "kitten", "ladder", "magnet", "napkin", "orange", "pencil", "rabbit", "saddle",
         "tunnel", "velvet", "walnut", "yellow", "zipper", "anchor", "basket", "copper", "dragon",
         "engine", "falcon", "guitar", "hammer", "island", "jacket", "kernel", "lantern", "mirror",
         "needle", "oyster", "pillow", "quiver", "ribbon", "sandal", "thimble", "violin", "whistle"]

CAPITALS = {
    "Australia": "Canberra", "Canada": "Ottawa", "Brazil": "Brasilia", "Turkey": "Ankara",
    "Nigeria": "Abuja", "Japan": "Tokyo", "Kenya": "Nairobi", "Egypt": "Cairo", "Peru": "Lima",
    "Chile": "Santiago", "Norway": "Oslo", "Sweden": "Stockholm", "Finland": "Helsinki",
    "Poland": "Warsaw", "Hungary": "Budapest", "Greece": "Athens", "Portugal": "Lisbon",
    "Vietnam": "Hanoi", "Thailand": "Bangkok", "Morocco": "Rabat", "Ghana": "Accra",
    "Pakistan": "Islamabad", "Bangladesh": "Dhaka", "Nepal": "Kathmandu", "New Zealand": "Wellington",
    "Austria": "Vienna", "Ireland": "Dublin", "Cuba": "Havana", "Colombia": "Bogota",
    "Venezuela": "Caracas", "Uruguay": "Montevideo", "Saudi Arabia": "Riyadh", "Iran": "Tehran",
    "Iraq": "Baghdad", "Philippines": "Manila", "South Korea": "Seoul", "Romania": "Bucharest",
    "Bulgaria": "Sofia", "Croatia": "Zagreb", "Serbia": "Belgrade", "Denmark": "Copenhagen",
    "Iceland": "Reykjavik", "Belgium": "Brussels", "Netherlands": "Amsterdam", "Jordan": "Amman",
    "Lebanon": "Beirut", "Senegal": "Dakar", "Uganda": "Kampala", "Zambia": "Lusaka",
    "Zimbabwe": "Harare", "Angola": "Luanda", "Mozambique": "Maputo",
}

# Atomic numbers above 21 only, so they cannot be confused with list numbering.
ELEMENTS = {
    "titanium": 22, "chromium": 24, "manganese": 25, "iron": 26, "cobalt": 27, "nickel": 28,
    "copper": 29, "zinc": 30, "gallium": 31, "germanium": 32, "arsenic": 33, "selenium": 34,
    "bromine": 35, "krypton": 36, "rubidium": 37, "strontium": 38, "zirconium": 40,
    "molybdenum": 42, "silver": 47, "cadmium": 48, "tin": 50, "antimony": 51, "iodine": 53,
    "xenon": 54, "cesium": 55, "barium": 56, "tungsten": 74, "platinum": 78, "gold": 79,
    "mercury": 80, "lead": 82, "bismuth": 83, "radon": 86, "radium": 88, "uranium": 92,
    "plutonium": 94,
}


def numbers_in(text):
    return {int(n) for n in re.findall(r"\d+", text)}


def distinct_and_absent(answers, task):
    """Answers must be unique and must not already appear in the task text."""
    return len(set(answers)) == len(answers) and not (set(answers) & numbers_in(task))


def fact_list(rng, table, n, ask, item_format=str):
    names = rng.sample(sorted(table), n)
    task = ask.format(items=", ".join(item_format(name) for name in names[:-1]) + f", and {names[-1]}")
    return task, [str(table[name]) for name in names]


def arithmetic_list(rng, n, make_item, intro):
    while True:
        items = [make_item(rng) for _ in range(n)]
        task = intro + " " + "; ".join(text for text, _ in items) + "."
        answers = [value for _, value in items]
        if distinct_and_absent(answers, task):
            return task, [str(a) for a in answers]


def product(lo_a, hi_a, lo_b, hi_b):
    def make(rng):
        a, b = rng.randint(lo_a, hi_a), rng.randint(lo_b, hi_b)
        return f"{a} times {b}", a * b
    return make


def triple_sum(rng):
    a, b, c = (rng.randint(112, 987) for _ in range(3))
    return f"{a} plus {b} plus {c}", a + b + c


def square(rng):
    a = rng.randint(32, 98)
    return f"{a} squared", a * a


def chain(rng, steps):
    """A start value and `steps` operations with integer results. Returns (text, values)."""
    value = rng.randint(12, 60)
    text, values = [f"Start with {value}."], [value]
    while len(values) <= steps:
        divisors = [d for d in range(2, 10) if value % d == 0 and value // d >= 10]
        op = rng.choice(["add", "subtract", "multiply"] + (["divide"] * 2 if divisors else []))
        if op == "add":
            n = rng.randint(13, 97)
            value, phrase = value + n, f"Add {n}."
        elif op == "subtract" and value > 40:
            n = rng.randint(11, min(89, value - 12))
            value, phrase = value - n, f"Subtract {n}."
        elif op == "multiply" and value < 4000:
            n = rng.randint(3, 8)
            value, phrase = value * n, f"Multiply by {n}."
        elif op == "divide":
            n = rng.choice(divisors)
            value, phrase = value // n, f"Divide by {n}."
        else:
            continue
        text.append(phrase)
        values.append(value)
    return " ".join(text), values


def good_final(values, task):
    """The final value must be distinctive: 3+ digits, never seen in the task or on the way."""
    final = values[-1]
    return final >= 100 and final not in values[:-1] and final not in numbers_in(task)


def sequential(rng, steps):
    while True:
        text, values = chain(rng, steps)
        task = f"{text} What is the final number?"
        if good_final(values, task):
            return task, [str(values[-1])]


def mixed(rng, problems, steps_range):
    while True:
        chains = [chain(rng, rng.randint(*steps_range)) for _ in range(problems)]
        parts = [f"Problem {chr(65 + i)}: {text}" for i, (text, _) in enumerate(chains)]
        task = ("Solve each of these independent problems and give the final number for each. "
                + " ".join(parts))
        finals = [values[-1] for _, values in chains]
        intermediates = {v for _, values in chains for v in values[:-1]}
        if (distinct_and_absent(finals, task) and min(finals) >= 100
                and not (set(finals) & intermediates)):
            return task, [str(f) for f in finals]


def build_hard(seed):
    rng = random.Random(seed)
    capitals = "What is the capital city of each of these countries: {items}?"
    elements = "What is the atomic number of each of these elements: {items}?"
    compute = "Compute each of the following:"
    parallel = [
        fact_list(rng, CAPITALS, 20, capitals),
        fact_list(rng, CAPITALS, 24, capitals),
        fact_list(rng, ELEMENTS, 18, elements),
        arithmetic_list(rng, 12, product(23, 98, 23, 98), compute),
        arithmetic_list(rng, 16, product(23, 98, 23, 98), compute),
        arithmetic_list(rng, 12, triple_sum, compute),
        arithmetic_list(rng, 10, product(112, 987, 12, 98), compute),
        arithmetic_list(rng, 15, square, compute),
    ]
    sequential_set = [sequential(rng, steps) for steps in (6, 6, 8, 8, 10, 10, 12, 12)]
    mixed_set = [mixed(rng, problems, (3, 5)) for problems in (4, 4, 5, 5, 6, 6, 8, 8)]
    questions = []
    for prefix, qtype, items in (("hp", "parallel", parallel), ("hs", "sequential", sequential_set),
                                 ("hm", "mixed", mixed_set)):
        for i, (task, expected) in enumerate(items, 1):
            questions.append({"id": f"{prefix}{i:02d}", "type": qtype, "task": task, "expected": expected})
    return questions


# ---------------------------------------------------------------------------
# Extra families for the full suite
# ---------------------------------------------------------------------------

def spell(d):
    return f"{d.day} {MONTHS[d.month - 1]} {d.year}"


def days_between(rng):
    start = date(rng.randint(1995, 2015), rng.randint(1, 12), rng.randint(1, 28))
    end = start + timedelta(days=rng.randint(130, 2900))
    return f"from {spell(start)} to {spell(end)}", (end - start).days


def to_binary(rng):
    n = rng.randint(37, 500)
    return f"{n}", int(bin(n)[2:])


def lcm_pair(rng):
    a, b = rng.randint(12, 60), rng.randint(12, 60)
    return f"{a} and {b}", math.lcm(a, b)


def reversal_list(rng, n):
    words = rng.sample(WORDS, n)
    task = "Reverse the letters of each of these words: " + ", ".join(words) + "."
    return task, [w[::-1] for w in words]


STORIES = [
    ("A warehouse starts the week with {start} crates.",
     {"add": "A delivery adds {n} crates.", "subtract": "An order removes {n} crates.",
      "multiply": "A restock multiplies the stock by {n}.", "divide": "The stock is split evenly across {n} depots, and we follow one depot."},
     "How many crates does it have at the end?"),
    ("A game character starts with {start} coins.",
     {"add": "She finds {n} coins.", "subtract": "She spends {n} coins.",
      "multiply": "A bonus multiplies her coins by {n}.", "divide": "She shares her coins equally among {n} players and keeps one share."},
     "How many coins does she have at the end?"),
]


def story_chain(rng, steps):
    """The same arithmetic as chain(), told as a story."""
    while True:
        text, values = chain(rng, steps)
        opening, phrases, closing = rng.choice(STORIES)
        sentences = [opening.format(start=values[0])]
        for op, n in re.findall(r"(Add|Subtract|Multiply by|Divide by) (\d+)\.", text):
            key = {"Add": "add", "Subtract": "subtract", "Multiply by": "multiply", "Divide by": "divide"}[op]
            sentences.append(phrases[key].format(n=n))
        task = " ".join(sentences) + " " + closing
        if good_final(values, task):
            return task, [str(values[-1])]


def lookup_chain(rng, steps):
    """A chain whose operands must be recalled first: atomic numbers feed the arithmetic."""
    while True:
        names = rng.sample(sorted(ELEMENTS), steps + 1)
        value = ELEMENTS[names[0]]
        values, parts = [value], [f"Start with the atomic number of {names[0]}."]
        for name in names[1:]:
            n = ELEMENTS[name]
            op = rng.choice(["add", "add", "subtract", "multiply"])
            if op == "subtract" and value - n < 15:
                op = "add"
            if op == "multiply":
                k = rng.randint(2, 5)
                value, phrase = value * k, f"Multiply by {k}."
            elif op == "add":
                value, phrase = value + n, f"Add the atomic number of {name}."
            else:
                value, phrase = value - n, f"Subtract the atomic number of {name}."
            parts.append(phrase)
            values.append(value)
        task = " ".join(parts) + " What is the final number?"
        if good_final(values, task) and values[-1] not in ELEMENTS.values():
            return task, [str(values[-1])]


def fan_in(rng, n, make_item, ask):
    """Independent parts whose results must then be combined into one total."""
    while True:
        items = [make_item(rng) for _ in range(n)]
        task = ask + " " + "; ".join(text for text, _ in items) + "."
        parts, total = [value for _, value in items], sum(value for _, value in items)
        if total not in parts and total not in numbers_in(task) and len(set(parts)) == n:
            return task, [str(total)]


def element_total(rng, n):
    names = rng.sample(sorted(ELEMENTS), n)
    total = sum(ELEMENTS[name] for name in names)
    task = ("Add together the atomic numbers of these elements and give the total: "
            + ", ".join(names) + ".")
    return task, [str(total)]


def build_full(seed):
    rng = random.Random(seed)
    capitals = "What is the capital city of each of these countries: {items}?"
    elements = "What is the atomic number of each of these elements: {items}?"
    compute = "Compute each of the following:"
    # (type, family, sizes, how to make a question of a given size, copies per size)
    families = [
        ("parallel", "capitals", [5, 10, 15, 20, 30, 40], lambda n: fact_list(rng, CAPITALS, n, capitals), 1),
        ("parallel", "atomic-numbers", [5, 10, 15, 20, 30], lambda n: fact_list(rng, ELEMENTS, n, elements), 1),
        ("parallel", "products-2x2", [4, 8, 12, 16, 24], lambda n: arithmetic_list(rng, n, product(23, 98, 23, 98), compute), 1),
        ("parallel", "products-3x2", [4, 8, 12], lambda n: arithmetic_list(rng, n, product(112, 987, 12, 98), compute), 1),
        ("parallel", "sums", [6, 12, 18, 24], lambda n: arithmetic_list(rng, n, triple_sum, compute), 1),
        ("parallel", "squares", [6, 12, 18], lambda n: arithmetic_list(rng, n, square, compute), 1),
        ("parallel", "days-between", [4, 8, 12], lambda n: arithmetic_list(
            rng, n, days_between, "How many days are there between each pair of dates (count the difference in days):"), 1),
        ("parallel", "to-binary", [4, 8, 12], lambda n: arithmetic_list(
            rng, n, to_binary, "Convert each of these decimal numbers to binary:"), 1),
        ("parallel", "lcm", [4, 8, 12], lambda n: arithmetic_list(
            rng, n, lcm_pair, "Find the least common multiple of each pair:"), 1),
        ("parallel", "reverse-words", [5, 10, 15], lambda n: reversal_list(rng, n), 1),
        ("sequential", "arithmetic-chain", [4, 6, 8, 10, 12, 16], lambda n: sequential(rng, n), 2),
        ("sequential", "story-chain", [4, 6, 8, 10], lambda n: story_chain(rng, n), 2),
        ("sequential", "lookup-chain", [3, 5, 7], lambda n: lookup_chain(rng, n), 2),
        ("mixed", "independent-chains", [3, 4, 6, 8, 10, 12, 16], lambda n: mixed(rng, n, (3, 4)), 2),
        ("fan-in", "total-of-products", [3, 5, 8, 12], lambda n: fan_in(
            rng, n, product(23, 98, 23, 98), "Compute each product, then add all the results together and give the total:"), 2),
        ("fan-in", "total-of-squares", [4, 8, 12], lambda n: fan_in(
            rng, n, square, "Compute each square, then add all the results together and give the total:"), 1),
        ("fan-in", "total-of-atomic-numbers", [4, 8, 12], lambda n: element_total(rng, n), 2),
    ]
    questions = []
    for qtype, family, sizes, make, copies in families:
        for position, size in enumerate(sizes):
            tier = TIERS[min(2, position * 3 // len(sizes))]
            for copy in range(copies):
                task, expected = make(size)
                questions.append({
                    "id": f"{family}-{size:02d}" + (f"-{chr(97 + copy)}" if copies > 1 else ""),
                    "type": qtype, "task": task, "expected": expected,
                    "family": family, "size": size, "tier": tier,
                    # Core subset: the first copy of the smallest and largest size per family.
                    "core": copy == 0 and position in (0, len(sizes) - 1),
                })
    return questions


# ---------------------------------------------------------------------------
# Document suite: every question comes with made-up reports. The answer is planted in
# each report among look-alike numbers, so it cannot be recalled, only read.
# ---------------------------------------------------------------------------

DEPOTS = ["Halvern", "Brackmoor", "Tessaly", "Quillmere", "Ostrava Fen", "Dunlow", "Marrowick", "Pellham",
          "Verity Cross", "Ashgrove", "Kestrel Bay", "Lowmere", "Thornby", "Wexcombe", "Calder Reach",
          "Imbry", "Nettlesham", "Orrin Vale", "Stanmoor", "Farrowgate", "Glaive Point", "Hexley",
          "Juniper Wharf", "Pikeworth", "Rookhaven", "Sablecroft", "Umberleigh", "Yarrowdene"]
OTHER_MONTHS = ["January", "February", "April", "May", "June"]
FILLER = [
    "The site employed {n} permanent staff and brought in agency cover during the busiest weeks.",
    "Forklift unit {n} was withdrawn for servicing and returned to the floor within the week.",
    "A routine fire drill cleared the building in {n} seconds, which the safety officer judged acceptable.",
    "Electricity use came to {n} kilowatt hours, slightly above the figure budgeted for the period.",
    "The night shift handled {n} pallets of mixed goods without a recorded incident.",
    "Drivers logged {n} kilometres on the regional routes, mostly on the northern loop.",
    "Inventory checks covered {n} storage bays and found the count within tolerance.",
    "The canteen served {n} meals, and the supplier contract was extended for another quarter.",
    "Roof repairs over loading dock {n} were finished ahead of the forecast rain.",
    "Customer service closed {n} enquiries, most of them about delivery windows.",
    "Training records show {n} hours of manual handling refreshers completed by floor staff.",
    "The yard resurfacing project used {n} tonnes of aggregate and stayed within its allowance.",
    "Security logged {n} visitor passes, in line with the previous period.",
    "Packaging waste sent for recycling weighed {n} kilograms after the new baler was installed.",
    "The depot manager chaired {n} planning meetings with the regional office.",
    "Scanner downtime totalled {n} minutes, traced to a firmware update that was later rolled back.",
]
MARCH_SHIPPED = ["In March the depot shipped {x} crates.", "March shipments from the depot came to {x} crates.",
                 "The depot shipped {x} crates during March."]
MARCH_RETURNED = ["Of the March shipments, {y} crates were returned.", "Customers returned {y} crates in March."]
MONTH_SHIPPED = "In {month} the depot shipped {n} crates."


def depot_report(rng, name, numbers, sentences, with_returns):
    """One report. `numbers` is a pool of unique values, so no figure repeats across a question."""
    shipped = numbers.pop()
    facts = [rng.choice(MARCH_SHIPPED).format(x=f"{shipped:,}")]
    returned = None
    if with_returns:
        returned = rng.randint(40, 400)
        facts.append(rng.choice(MARCH_RETURNED).format(y=returned))
    body = [MONTH_SHIPPED.format(month=m, n=f"{numbers.pop():,}") for m in rng.sample(OTHER_MONTHS, 3)]
    body += [rng.choice(FILLER).format(n=rng.randint(2, 990)) for _ in range(sentences - len(body) - len(facts))]
    rng.shuffle(body)
    for fact in facts:  # never first or last, where a skim would catch it
        body.insert(rng.randint(2, len(body) - 2), fact)
    text = f"Operations report for the {name} depot. " + " ".join(body)
    return text, shipped, returned


DOC_TASKS = {
    "doc-lookup": ("parallel", "Each document is an operations report for one depot. For every depot, "
                   "report how many crates it shipped in March."),
    "doc-total": ("fan-in", "Each document is an operations report for one depot. What is the total number "
                  "of crates shipped in March across all the depots? Give the total."),
    "doc-net": ("parallel", "Each document is an operations report for one depot. For every depot, report its "
                "net March shipments: the crates it shipped in March minus the crates returned in March."),
}


def doc_question(rng, family, n_docs, sentences):
    qtype, task = DOC_TASKS[family]
    while True:
        numbers = rng.sample(range(1200, 9900), n_docs * 4)
        documents, shipped, returned = [], [], []
        for i, name in enumerate(rng.sample(DEPOTS, n_docs), 1):
            text, s, r = depot_report(rng, name, numbers, sentences, family == "doc-net")
            documents.append({"id": f"D{i}", "title": f"{name} depot operations report", "text": text})
            shipped.append(s)
            returned.append(r)
        answers = ([sum(shipped)] if family == "doc-total" else
                   [s - r for s, r in zip(shipped, returned)] if family == "doc-net" else shipped)
        every_number = [int(n.replace(",", "")) for d in documents for n in re.findall(r"\d[\d,]*", d["text"])]
        # A computed answer must not already be printed somewhere in the documents.
        if family == "doc-lookup" or not (set(answers) & set(every_number)):
            if len(set(answers)) == len(answers):
                return qtype, task, [str(a) for a in answers], documents


def build_docs(seed):
    rng = random.Random(seed)
    # (family, documents per question, sentences per document, copies)
    plan = [("doc-lookup", [4, 8, 16, 24], 14, 2), ("doc-lookup-long", [4, 8, 16, 24], 55, 1),
            ("doc-total", [4, 8, 16, 24], 14, 1), ("doc-total-long", [4, 8, 16], 55, 1),
            ("doc-net", [4, 8, 16], 14, 1)]
    questions = []
    for family, sizes, sentences, copies in plan:
        for position, size in enumerate(sizes):
            for copy in range(copies):
                qtype, task, expected, documents = doc_question(rng, family.replace("-long", ""), size, sentences)
                questions.append({
                    "id": f"{family}-{size:02d}" + (f"-{chr(97 + copy)}" if copies > 1 else ""),
                    "type": qtype, "task": task, "expected": expected, "family": family, "size": size,
                    "tier": TIERS[min(2, position * 3 // len(sizes))],
                    "core": copy == 0 and position in (0, len(sizes) - 1), "documents": documents,
                })
    return questions


def check_docs(questions):
    """Re-read every report with its own patterns and recompute the answers."""
    for q in questions:
        shipped, returned = [], []
        for d in q["documents"]:
            march = re.findall(r"(?:In March the depot shipped|March shipments from the depot came to|"
                               r"The depot shipped) ([\d,]+) crates(?: during March)?\.", d["text"])
            assert len(march) == 1, f"{q['id']} {d['id']}: {march}"
            shipped.append(int(march[0].replace(",", "")))
            back = re.findall(r"(?:Of the March shipments, |Customers returned )(\d+) crates", d["text"])
            returned.append(int(back[0]) if back else 0)
        family = q["family"].replace("-long", "")
        derived = ([sum(shipped)] if family == "doc-total" else
                   [s - r for s, r in zip(shipped, returned)] if family == "doc-net" else shipped)
        assert [str(a) for a in derived] == q["expected"], f"{q['id']}: {derived} != {q['expected']}"
        assert len({d["id"] for d in q["documents"]}) == q["size"]
    assert len({q["id"] for q in questions}) == len(questions), "duplicate question ids"


# ---------------------------------------------------------------------------
# v3 suite: a grid of document tasks, three sizes per family (see V3 below and the README).
# Answers are computed tokens printed nowhere, or (V3_PRINTED) a figure or code to pick out.
# ---------------------------------------------------------------------------

PLACES = [a + b for a in ("Hal", "Brack", "Tess", "Quill", "Dun", "Marro", "Pell", "Ash", "Low", "Thorn",
                          "Wex", "Cald", "Im", "Nettle", "Orr", "Stan")
          for b in ("vern", "moor", "mere", "wick", "ham", "grove", "by", "combe", "sham", "gate", "ley",
                    "worth", "haven", "croft", "leigh", "dene")]
NETWORKS = ["Corvane", "Ostler", "Varn", "Meridew"]  # only the first one counts in noise-total
STATUSES = ["approved", "on review", "suspended"]
NOT_INSPECTED = ["The depot was not inspected in March.",
                 "The depot passed an inspection in February but was not inspected in March."]
RULES = ("A depot is suspended if it logged more than {a} safety incidents in March. "
         "If it is not suspended, it is placed on review when its March on-time rate was below {b} percent, "
         "but a depot that passed an inspection in March is excused from this on-time rule. "
         "A depot that is not suspended is also placed on review when more than {c} crates were returned "
         "to it in March. In every other case the depot is approved.")


# Look-alike figures that are not the depot's own March shipments.
CONFUSERS = ["The neighbouring {other} depot shipped {n} crates in March.",
             "In March of the previous year the depot shipped {n} crates.",
             "The March target for the depot was {n} crates.",
             "In March the depot received {n} crates from suppliers."]


class Figures:
    """Hands out numbers that never repeat within a question, answers included."""

    def __init__(self, rng):
        self.rng, self.used = rng, set()

    def new(self, lo=1200, hi=9900):
        while True:
            n = self.rng.randint(lo, hi)
            if self.claim(n):
                return n

    def claim(self, *values):
        if len(set(values)) < len(values) or self.used & set(values):
            return False
        self.used.update(values)
        return True


def v3_report(rng, opening, facts, sentences):
    """The facts hidden among filler, never first or last."""
    body = [rng.choice(FILLER).format(n=rng.randint(2, 990)) for _ in range(max(4, sentences - len(facts)))]
    for fact in facts:
        body.insert(rng.randint(2, len(body) - 2), fact)
    return opening + " " + " ".join(body)


def distractors(rng, figures):
    return ([MONTH_SHIPPED.format(month=m, n=f"{figures.new():,}") for m in rng.sample(OTHER_MONTHS, 3)]
            + [c.format(other=rng.choice(PLACES), n=f"{figures.new():,}") for c in CONFUSERS])


def shipping_report(rng, figures, name, sentences, extra=()):
    shipped = figures.new()
    facts = [rng.choice(MARCH_SHIPPED).format(x=f"{shipped:,}"), *extra, *distractors(rng, figures)]
    text = v3_report(rng, f"Operations report for the {name} depot.", facts, sentences)
    return (f"{name} depot operations report", text), shipped


def v3_read(rng, n, sentences, total=False, noise=False):
    figures, docs, counted = Figures(rng), [], []
    relevant = [True] * (n - n * 3 // 8 if noise else n) + [False] * (n * 3 // 8 if noise else 0)
    rng.shuffle(relevant)
    for name, counts in zip(rng.sample(PLACES, n), relevant):
        network = NETWORKS[0] if counts else rng.choice(NETWORKS[1:])
        doc, shipped = shipping_report(rng, figures, name, sentences,
                                       [f"The depot belongs to the {network} freight network."] if noise else [])
        docs.append(doc)
        counted += [shipped] if counts else []
    return [sum(counted)] if total else counted, docs


def v3_compute(rng, n, sentences, total=False, runs=10):
    figures, docs, crates = Figures(rng), [], []
    for name in rng.sample(PLACES, n):
        while True:
            loads = [(rng.randint(23, 98), rng.randint(12, 48)) for _ in range(runs)]
            if figures.claim(sum(p * c for p, c in loads)):
                break
        facts = [f"Dispatch run {run} in March carried {p} pallets of {c} crates each."
                 for run, (p, c) in enumerate(loads, 1)]
        facts += [MONTH_SHIPPED.format(month=m, n=f"{figures.new():,}") for m in rng.sample(OTHER_MONTHS, 2)]
        docs.append((f"{name} depot operations report",
                     v3_report(rng, f"Operations report for the {name} depot.", facts, sentences)))
        crates.append(sum(p * c for p, c in loads))
    return [sum(crates)] if total else crates, docs


def v3_cross_net(rng, n, sentences):
    """Shipments in the depot's report, returns in a separate statement that names the depot."""
    figures, docs, nets = Figures(rng), [], []
    for k, name in enumerate(rng.sample(PLACES, n // 2), 1):
        doc, shipped = shipping_report(rng, figures, name, sentences)
        while True:
            returned = rng.randint(40, 400)
            if shipped - returned > 990 and figures.claim(shipped - returned):  # filler runs up to 990
                break
        facts = [f"This statement covers the {name} depot.", f"In March, {returned} crates were returned to the depot."]
        facts += [f"In {m}, {rng.randint(40, 400)} crates were returned to the depot." for m in rng.sample(OTHER_MONTHS, 2)]
        docs += [doc, (f"Returns statement {k}", v3_report(
            rng, "Returns statement from the customer service office.", facts, sentences // 2))]
        nets.append(shipped - returned)
    rng.shuffle(docs)
    return nets, docs


def v3_conflict_net(rng, n, sentences):
    """Some depots have a memo with a different March figure; the later document wins."""
    figures, docs, nets = Figures(rng), [], []
    names = rng.sample(PLACES, n * 2 // 3)
    with_memo = rng.sample(names, n - len(names))
    for name in names:
        report_day = rng.randint(6, 22)
        memo_later = with_memo.index(name) % 2 == 0 if name in with_memo else False
        memo_day = rng.randint(report_day + 1, 28) if memo_later else rng.randint(1, report_day - 1)
        while True:
            reported, memo, returned = rng.randint(1500, 9900), rng.randint(1500, 9900), rng.randint(40, 400)
            believed, other = (memo, reported) if memo_later else (reported, memo)
            if figures.claim(reported, memo, believed - returned, other - returned):
                break
        extra = [rng.choice(MARCH_RETURNED).format(y=returned), f"This report was issued on {report_day} April."]
        facts = [rng.choice(MARCH_SHIPPED).format(x=f"{reported:,}"), *extra, *distractors(rng, figures)]
        docs.append((f"{name} depot operations report",
                     v3_report(rng, f"Operations report for the {name} depot.", facts, sentences)))
        if name in with_memo:
            facts = [f"This memo concerns the {name} depot.", f"This memo was issued on {memo_day} April.",
                     f"According to this memo, the depot shipped {memo:,} crates in March."]
            docs.append((f"Figures memo {with_memo.index(name) + 1}",
                         v3_report(rng, "Figures memo from the regional office.", facts, sentences // 2)))
        nets.append(believed - returned)
    rng.shuffle(docs)
    return nets, docs


def v3_write(rng, n, sentences, records=8):
    figures, docs, tags = Figures(rng), [], []
    for name in rng.sample(PLACES, n):
        facts = []
        for _ in range(records):
            goods = rng.choice(WORDS)
            while True:
                number, cartons = rng.randint(1200, 9900), rng.randint(12, 96)
                if figures.claim(number, number + cartons):
                    break
            facts.append(f"Consignment {number} took {cartons} cartons of {goods} to {rng.choice(PLACES)}.")
            tags.append(f"{goods}{number + cartons}")
        docs.append((f"{name} depot dispatch ledger",
                     v3_report(rng, f"Dispatch ledger of the {name} depot.", facts, sentences)))
    return tags, docs


def v3_rules(rng, n, sentences, charters=False):
    """A status decided by rules: in the depot's own file, or in its region's separate charter."""
    figures, docs, codes = Figures(rng), [], []
    names = rng.sample(PLACES, n + 16)
    regions = names[n:n + max(2, n // 8)] if charters else []

    def thresholds():
        return {"a": rng.randint(2, 4), "b": rng.randint(88, 95), "c": rng.randrange(150, 310, 10)}

    region_rules = {region: thresholds() for region in regions}
    for name in names[:n - len(regions)]:
        region = rng.choice(regions) if charters else None
        t = region_rules[region] if charters else thresholds()
        incidents = max(0, t["a"] + rng.choice([-2, -1, 0, 0, 1]))
        on_time = t["b"] + rng.choice([-3, -1, 0, 1, 3])
        inspected = rng.random() < 0.4
        returned = t["c"] + rng.choice([-60, -10, 0, 10, 60])
        status = ("suspended" if incidents > t["a"] else
                  "on review" if (on_time < t["b"] and not inspected) or returned > t["c"] else "approved")
        code = {s: "".join(rng.sample("ABCDEFGHJKLMNPQRSTUVWXYZ", 2)) + str(figures.new()) for s in STATUSES}
        facts = [
            f"The depot logged {incidents} safety incidents in March.",
            f"In February the depot logged {rng.randint(0, 6)} safety incidents.",
            f"Its on-time rate for March was {on_time} percent.",
            f"Its on-time rate for February was {rng.randint(84, 99)} percent.",
            "The depot passed an inspection in March." if inspected else rng.choice(NOT_INSPECTED),
            f"Customers returned {returned} crates in March.",
            "Clearance codes for this file: " + ", ".join(f"{code[s]} if {s}" for s in STATUSES) + ".",
            f"The depot belongs to the {region} region." if charters else RULES.format(**t),
        ]
        docs.append((f"{name} depot compliance file",
                     v3_report(rng, f"Compliance file for the {name} depot.", facts, sentences)))
        codes.append(code[status])
    for region in regions:
        docs.append((f"{region} regional charter", v3_report(
            rng, f"Charter of the {region} region.", [RULES.format(**region_rules[region])], sentences // 2)))
    return codes, docs


REPORTS = "Each document is an operations report for one depot. "
NET = "For every depot, report its net March shipments: the crates it shipped in March minus the crates returned in March."
CODE = "For every depot, work out its March status and report the clearance code for that status."
V3_SIZES = [8, 32, 128]
V3_PRINTED = ("read-each", "rules-code", "cross-rules")  # the answer is a figure or code found in a document
# family: (type, task, generator, options). Grid position: bulk of work / dependency / trust.
V3 = {
    "read-each": ("parallel", REPORTS + "For every depot, report how many crates it shipped in March.",
                  v3_read, {"sentences": 30}),                                    # reading / independent / clean
    "read-total": ("fan-in", REPORTS + "What is the total number of crates shipped in March across all the "
                   "depots? Give the total.", v3_read, {"sentences": 20, "total": True}),  # reading / fan-in
    "noise-total": ("fan-in", "The documents are operations reports from depots of several freight networks; each "
                    "report says which network its depot belongs to. Counting only depots of the Corvane network, "
                    "what is the total number of crates shipped in March? Give the total.",
                    v3_read, {"sentences": 20, "total": True, "noise": True}),    # irrelevant documents mixed in
    "conflict-net": ("cross-doc", "The documents are depot operations reports and figures memos. Each depot has one "
                     "operations report, which gives the crates it shipped and the crates returned in March. Some "
                     "depots also have a figures memo, which names the depot and gives a different March shipment "
                     "figure. Every document states the date it was issued. Where a report and a memo disagree, "
                     "believe whichever was issued later. " + NET, v3_conflict_net, {"sentences": 20}),
    "cross-net": ("cross-doc", "The documents are depot operations reports and returns statements. Each depot has one "
                  "operations report, which gives the crates it shipped in March, and one separate returns "
                  "statement, which names the depot it covers and gives the crates returned to it in March. " + NET,
                  v3_cross_net, {"sentences": 20}),                               # needs two documents per answer
    "write-lines": ("parallel", "Each document is the dispatch ledger of one depot and lists several consignments. "
                    "For every consignment in every ledger, write one line in exactly this form: 'Consignment TAG "
                    "left DEPOT for DESTINATION carrying N cartons of GOODS.' TAG is the goods word followed "
                    "immediately, with no space, by the sum of the consignment number and the number of cartons; "
                    "for example, consignment 7 carrying 5 cartons of lamp gets the tag lamp12.", v3_write, {"sentences": 16}),  # writing-heavy
    "compute-each": ("parallel", REPORTS + "It lists the depot's dispatch runs in March, with the number of pallets "
                     "on each run and how many crates each pallet held. For every depot, report the total number of crates it "
                     "dispatched in March.", v3_compute, {"sentences": 20}),      # computing / independent
    "compute-total": ("fan-in", REPORTS + "It lists the depot's dispatch runs in March, with the number of pallets "
                      "on each run and how many crates each pallet held. What is the total number of crates dispatched in March "
                      "across all the depots? Give the total.", v3_compute, {"sentences": 20, "total": True}),
    "rules-code": ("parallel", "Each document is the compliance file of one depot. It states the rules for the "
                   "depot's March status (approved, on review, or suspended), the facts needed to apply them, and a "
                   "different clearance code for each status. " + CODE, v3_rules, {"sentences": 20}),
    "cross-rules": ("cross-doc", "The documents are depot compliance files and regional charters. Each compliance file "
                    "gives the depot's region, its March facts, and a different clearance code for each possible "
                    "status (approved, on review, or suspended). The rules for deciding the status are in the "
                    "charter of the depot's region. " + CODE, v3_rules, {"sentences": 20, "charters": True}),
}


def build_v3(seed):
    questions = []
    for family, (qtype, task, make, options) in V3.items():
        for tier, size in zip(TIERS, V3_SIZES):
            for copy in "ab":
                # Seeded per question, so retuning one family leaves the others unchanged.
                expected, docs = make(random.Random(f"{seed}-{family}-{size}-{copy}"), size, **options)
                questions.append({
                    "id": f"{family}-{size:03d}-{copy}", "type": qtype, "task": task,
                    "expected": [str(e) for e in expected], "family": family, "size": size, "tier": tier,
                    "core": copy == "a",
                    "documents": [{"id": f"D{i}", "title": title, "text": text}
                                  for i, (title, text) in enumerate(docs, 1)],
                })
    return questions


def one(pattern, text):
    found = re.findall(pattern, text)
    assert len(found) == 1, f"{pattern!r} matched {len(found)} times"
    return found[0]


def number(pattern, text):
    return int(one(pattern, text).replace(",", ""))


SHIPPED = (r"(?:In March the depot shipped|March shipments from the depot came to|The depot shipped) "
           r"([\d,]+) crates(?: during March)?\.")


def v3_status(facts, rules):
    if number(r"The depot logged (\d+) safety incidents in March", facts) > number(r"more than (\d+) safety", rules):
        return "suspended"
    excused = "The depot passed an inspection in March." in facts
    slow = number(r"rate for March was (\d+) percent", facts) < number(r"below (\d+) percent", rules)
    many_returns = (number(r"Customers returned (\d+) crates in March", facts)
                    > number(r"more than (\d+) crates were returned", rules))
    return "on review" if many_returns or (slow and not excused) else "approved"


def v3_answers(q):
    """Re-read the documents with separate patterns and recompute the answers."""
    family, texts = q["family"], [d["text"] for d in q["documents"]]
    reports = [t for t in texts if t.startswith("Operations report")]
    depot = r"(?:for|covers|concerns) the (\w+) depot"
    if family in ("read-each", "read-total"):
        values = [number(SHIPPED, t) for t in texts]
    elif family == "noise-total":
        values = [number(SHIPPED, t) for t in texts if f"belongs to the {NETWORKS[0]} freight network" in t]
    elif family.startswith("compute"):
        values = [sum(int(p) * int(c) for p, c in re.findall(r"in March carried (\d+) pallets of (\d+) crates each", t))
                  for t in texts]
    elif family == "cross-net":
        returned = {one(depot, t): number(r"In March, (\d+) crates were returned", t)
                    for t in texts if t.startswith("Returns statement")}
        values = [number(SHIPPED, t) - returned[one(depot, t)] for t in reports]
    elif family == "conflict-net":
        day = r"was issued on (\d+) April"
        memos = {one(depot, t): t for t in texts if t.startswith("Figures memo")}
        values = []
        for t in reports:
            shipped, memo = number(SHIPPED, t), memos.get(one(depot, t))
            if memo and number(day, memo) > number(day, t):
                shipped = number(r"the depot shipped ([\d,]+) crates in March", memo)
            values.append(shipped - number(r"(?:Of the March shipments, |Customers returned )(\d+) crates", t))
    elif family == "write-lines":
        values = [goods + str(int(n) + int(cartons)) for t in texts
                  for n, cartons, goods in re.findall(r"Consignment (\d+) took (\d+) cartons of (\w+) to", t)]
    else:
        charters = {one(r"Charter of the (\w+) region", t): t for t in texts if t.startswith("Charter")}
        values = []
        for t in texts:
            if t.startswith("Compliance file"):
                rules = charters[one(r"belongs to the (\w+) region", t)] if charters else t
                values.append(one(rf"(\w+) if {v3_status(t, rules)}[,.]", t))
    return [str(sum(values))] if family.endswith("total") else [str(v) for v in values]


def check_v3(questions):
    from swarm_lab import grade
    for q in questions:
        # Sorted, because some families shuffle their documents.
        assert sorted(v3_answers(q)) == sorted(q["expected"]), f"{q['id']}: answers do not match the documents"
        assert len(set(q["expected"])) == len(q["expected"]), f"{q['id']}: duplicate answers"
        assert len(q["documents"]) == q["size"], q["id"]
        everything = q["task"] + " " + " ".join(d["title"] + " " + d["text"] for d in q["documents"])
        # Computed answers must be printed nowhere; looked-up ones must at least be absent from the task.
        giveaway = grade(q["task"] if q["family"] in V3_PRINTED else everything, q["expected"])["found"]
        assert not giveaway, f"{q['id']}: answers already printed: {giveaway[:5]}"
        assert grade("; ".join(q["expected"]), q["expected"])["correct"], q["id"]
    assert len({q["id"] for q in questions}) == len(questions), "duplicate question ids"


# ---------------------------------------------------------------------------
# Independent checker: recompute every arithmetic answer from the task text.
# ---------------------------------------------------------------------------

def solve_chain(text):
    value = int(re.search(r"Start with (\d+)\.", text).group(1))
    for op, n in re.findall(r"(Add|Subtract|Multiply by|Divide by) (\d+)\.", text):
        n = int(n)
        if op == "Divide by":
            assert value % n == 0, f"non-integer division in: {text}"
        value = {"Add": value + n, "Subtract": value - n, "Multiply by": value * n,
                 "Divide by": value // n}[op]
    return value


def solve_story(task):
    value = int(re.search(r"(?:with|has) (\d+) (?:crates|coins)", task).group(1))
    for sentence in task.split(". ")[1:]:
        n = re.search(r"\d+", sentence)
        if not n:
            continue
        n = int(n.group())
        if re.search(r"adds|finds", sentence):
            value += n
        elif re.search(r"removes|spends", sentence):
            value -= n
        elif "multiplies" in sentence:
            value *= n
        elif re.search(r"split|shares", sentence):
            assert value % n == 0, f"non-integer division in: {task}"
            value //= n
    return value


def solve_lookup(task):
    value = None
    for sentence in task.split(". "):
        name = re.search(r"atomic number of (\w+)", sentence)
        n = ELEMENTS[name.group(1)] if name else None
        if sentence.startswith("Start"):
            value = n
        elif sentence.startswith("Add"):
            value += n
        elif sentence.startswith("Subtract"):
            value -= n
        elif sentence.startswith("Multiply"):
            value *= int(re.search(r"\d+", sentence).group())
    return value


def parse_date(text):
    day, month, year = text.split()
    return date(int(year), MONTHS.index(month) + 1, int(day))


def solve_from_text(task):
    """Answers derived only from the wording; None when the answer is a table lookup."""
    items = task.split(":", 1)[1].strip(" .?").split(";") if ":" in task else []
    if task.startswith("Start with the atomic number"):
        return [solve_lookup(task)]
    if task.startswith(("A warehouse", "A game character")):
        return [solve_story(task)]
    if task.startswith("How many days"):
        return [(parse_date(b) - parse_date(a)).days
                for a, b in (re.match(r"\s*from (.+) to (.+)", item).groups() for item in items)]
    if task.startswith("Convert each"):
        return [int(format(int(item), "b")) for item in items]
    if task.startswith("Find the least common multiple"):
        return [math.lcm(*(int(x) for x in re.findall(r"\d+", item))) for item in items]
    if task.startswith("Reverse the letters"):
        return ["".join(reversed(word.strip())) for word in items[0].split(",")]
    if task.startswith(("Compute each product, then", "Compute each square, then")):
        return [sum(math.prod(int(x) for x in re.findall(r"\d+", item)) if "times" in item
                    else int(re.search(r"\d+", item).group()) ** 2 for item in items)]
    if task.startswith("Add together the atomic numbers"):
        return [sum(ELEMENTS[name.strip()] for name in items[0].split(","))]
    if task.startswith("Start with"):
        return [solve_chain(task)]
    if task.startswith("Solve each"):
        return [solve_chain(part) for part in re.split(r"Problem [A-Z]: ", task)[1:]]
    if task.startswith("Compute each"):
        answers = []
        for item in task.split(":", 1)[1].strip(" .").split(";"):
            n = [int(x) for x in re.findall(r"\d+", item)]
            answers.append(n[0] * n[1] if "times" in item else n[0] ** 2 if "squared" in item else sum(n))
        return answers
    return None


def check(questions):
    for q in questions:
        derived = solve_from_text(q["task"])
        if derived is not None:
            assert [str(a) for a in derived] == q["expected"], f"{q['id']}: {derived} != {q['expected']}"
        else:
            table = CAPITALS if "capital" in q["task"] else ELEMENTS
            lookup = {k.lower(): str(v) for k, v in table.items()}
            names = re.split(r", and |, ", q["task"].split(": ", 1)[1].rstrip("?"))
            assert [lookup[n.lower()] for n in names] == q["expected"], q["id"]
        assert len(set(q["expected"])) == len(q["expected"]), f"{q['id']}: duplicate answers"
    assert len({q["id"] for q in questions}) == len(questions), "duplicate question ids"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--suite", choices=sorted(OUTPUTS), default="v3")
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--out", help="output file (default: the suite's own file)")
    args = parser.parse_args()
    if args.suite == "docs":
        questions = build_docs(args.seed)
        check_docs(questions)
    elif args.suite == "v3":
        questions = build_v3(args.seed)
        check_v3(questions)
    else:
        questions = (build_full if args.suite == "full" else build_hard)(args.seed)
        check(questions)
    out = Path(args.out or OUTPUTS[args.suite])
    out.write_text("\n".join(json.dumps(q) for q in questions) + "\n", encoding="utf-8")
    print(f"Wrote {len(questions)} checked questions to {out}")


if __name__ == "__main__":
    main()
