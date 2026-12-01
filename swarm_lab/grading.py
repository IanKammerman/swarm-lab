"""Keyword grading: score = fraction of expected keywords found in the answer.

A keyword may list alternatives with "|", e.g. "Persian|Farsi". Questions that carry an
`evaluation` block are scored by their benchmark's own grader instead.
"""

import re
import unicodedata


def normalize(text):
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c)).casefold()
    return re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", text)  # 1,024 -> 1024


def keyword_found(keyword, normalized_answer):
    for alt in keyword.split("|"):
        alt = normalize(alt.strip())
        if not alt:
            continue
        # Whole word, and not a fragment of a larger number: 3.14 does not contain 14,
        # 14.5 is not 14, but 14.0 and 14.00 are.
        pattern = r"(?<!\w)(?<!\d[.,])" + re.escape(alt) + r"(?!\w)(?![.,]\d*[1-9])"
        if re.search(pattern, normalized_answer):
            return True
    return False


def grade(answer, expected):
    text = normalize(answer or "")
    found = [kw for kw in expected if keyword_found(kw, text)]
    missed = [kw for kw in expected if kw not in found]
    score = len(found) / len(expected) if expected else 0.0
    return {"score": score, "correct": bool(expected) and not missed, "found": found, "missed": missed}


def grade_answer(answer, expected, evaluation=None):
    if evaluation:
        from .benchmark_scoring import grade_benchmark
        return grade_benchmark(answer, evaluation)
    return grade(answer, expected)
