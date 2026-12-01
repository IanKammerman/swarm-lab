"""Tests that need no downloads, API keys or network: they run on a fresh clone."""

import pytest

import swarm_lab as lab

EXPECTED = ["14", "1024", "Persian|Farsi"]


@pytest.mark.parametrize("answer, found", [
    ("", []),
    ("3.14 and 14.5", []),
    ("14.0", ["14"]),
    ("1,024 items", ["1024"]),
    ("They speak Farsi", ["Persian|Farsi"]),
    ("PERSIAN, 14 and 1024", EXPECTED),
])
def test_keyword_grading(answer, found):
    graded = lab.grade(answer, EXPECTED)
    assert sorted(graded["found"]) == sorted(found)
    assert graded["correct"] == (len(found) == len(EXPECTED))


def test_keywords_match_whole_words_and_ignore_accents():
    assert not lab.grade("Agra", ["Ag"])["correct"]
    assert lab.grade("Bogotá", ["Bogota"])["correct"]


def test_plan_falls_back_to_the_whole_task():
    assert lab.parse_plan("not json", 4, "the task", ["D1"]) == [{"subtask": "the task", "documents": ["D1"]}]
    assert lab.parse_plan("not json", 4, "the task", fallback=False) == []


def test_plan_keeps_known_documents_and_the_size_limit():
    reply = 'Sure: [{"subtask": "read D1", "documents": ["D1", "D9"]}, "also check D2", "third"]'
    assert lab.parse_plan(reply, 2, "task", ["D1", "D2"]) == [
        {"subtask": "read D1", "documents": ["D1"]},
        {"subtask": "also check D2", "documents": ["D2"]},
    ]


def test_structured_report_parsing():
    report = lab.parse_report('Here: [{"item": "D1", "value": 7, "confidence": "HIGH"}]')
    assert report == [{"item": "D1", "value": "7", "quote": "", "confidence": "high"}]
    assert lab.parse_report("no list here") is None


def test_wilson_interval_stays_inside_zero_and_one():
    assert lab.wilson_interval(0, 0) == (0.0, 1.0)
    low, high = lab.wilson_interval(10, 10)
    assert 0.6 < low < 1.0 and high == 1.0


def test_default_question_set_is_valid():
    questions = lab.load_questions()
    assert len(questions) == 60
    assert lab.validate_questions(questions) == []


def test_mock_experiment_saves_resumes_and_summarizes(tmp_path):
    db = tmp_path / "runs.db"
    questions = [q for q in lab.load_questions() if q.get("core") and q["size"] == 8][:2]
    cfg = lab.ExperimentConfig(provider="mock", swarm_sizes=[2], resume="test", second_round=True,
                               structured_reports=True)
    lab.run_experiment(cfg, questions, db_path=db)
    lab.run_experiment(cfg, questions, db_path=db)

    rows = lab.load_runs(["test"], db)
    assert len(rows) == 4
    assert {r["config"] for r in rows} == {"single", "swarm-2-sr-r2"}
    assert lab.estimate_llm_calls(cfg, len(questions)) == 2 * (1 + 7)
    assert {s["config"] for s in lab.summarize(rows, by=None)} == {"single", "swarm-2-sr-r2"}
    assert "swarm-2-sr-r2" in lab.format_summary(rows)
