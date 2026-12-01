import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import optbench
import setup_benchmarks as setup

import swarm_lab as lab
from swarm_lab import benchmark_scoring as scoring
from swarm_lab import experiment, providers, storage

HAVE_BENCHMARKS = ((scoring.VENDOR / "longbench").exists()
                   and (lab.QUESTIONS_DIR / "questions_benchmark_ruler_pilot.jsonl").exists())
needs_benchmarks = unittest.skipUnless(HAVE_BENCHMARKS, "run: python scripts/setup_benchmarks.py --download")


@needs_benchmarks
class MetricsTests(unittest.TestCase):
    def test_longbench_uses_final_format_not_keyword_presence(self):
        ev = {"scorer": "longbench_v2", "answers": ["A"]}
        self.assertEqual(scoring.grade_benchmark("A is possible. The correct answer is (B)", ev)["score"], 0)
        self.assertEqual(scoring.grade_benchmark("The correct answer is **(A)**", ev)["score"], 1)
        self.assertEqual(scoring.grade_benchmark("A", ev)["score"], 0)

    def test_musique_f1_aliases_and_final_answer(self):
        ev = {"scorer": "musique_answer", "answers": ["New York City", "NYC"]}
        wrong = scoring.grade_benchmark("I considered NYC.\nFinal answer: Boston", ev)
        self.assertEqual(wrong["score"], 0)
        self.assertTrue(scoring.grade_benchmark("Final answer: NYC", ev)["correct"])
        partial = scoring.grade_benchmark("Final answer: New York", ev)
        self.assertAlmostEqual(partial["score"], .8)
        self.assertFalse(partial["correct"])

    def test_ruler_retains_upstream_partial_credit(self):
        ev = {"scorer": "ruler_all", "answers": ["ALPHA", "BETA"]}
        g = scoring.grade_benchmark("alpha", ev)
        self.assertEqual(g["score"], .5)
        self.assertFalse(g["correct"])
        self.assertEqual(scoring.grade_benchmark("alpha beta", ev)["score"], 1)

    def test_livebench_all_supported_tasks(self):
        cases = [("zebra_puzzle", "1, red", "<solution>1, red</solution>"),
                 ("spatial", "3", "**3**"),
                 ("web_of_lies_v2", "yes, no, unknown", "<solution>yes, no, unknown</solution>")]
        for task, answer, response in cases:
            ev = {"scorer": "livebench_reasoning", "answers": [answer], "task": task, "release_date": "2024-11-25"}
            with self.subTest(task=task):
                self.assertEqual(scoring.grade_benchmark(response, ev)["score"], 1)
                self.assertEqual(scoring.grade_benchmark("", ev)["score"], 0)

    def test_legacy_grading_unchanged(self):
        for answer in ("", "14.5", "14.0", "1,024", "Persian"):
            expected = ["14", "1024", "Persian|Farsi"]
            self.assertEqual(lab.grade_answer(answer, expected), lab.grade(answer, expected))


@needs_benchmarks
class DatasetTests(unittest.TestCase):
    def test_sets_disjoint_valid_and_manifest_matches(self):
        for name in setup.REPOS:
            with self.subTest(benchmark=name):
                ids = []
                for split in ("pilot", "holdout"):
                    path = lab.QUESTIONS_DIR / f"questions_benchmark_{name}_{split}.jsonl"
                    questions = lab.load_questions(path)
                    self.assertEqual(len(questions), 30)
                    self.assertEqual(lab.validate_questions(questions), [])
                    ids.append({q["id"] for q in questions})
                    manifest = json.loads((setup.BASE / f"{name}_{split}.manifest.json").read_text())
                    self.assertEqual(setup.digest(path), manifest["question_sha256"])
                    for q in questions:
                        self.assertEqual(q["evaluation"]["study_split"], split)
                        self.assertEqual(lab.grade_answer("", q["expected"], q["evaluation"])["score"], 0)
                self.assertFalse(ids[0] & ids[1])

    def test_optimization_bench_tasks_are_pinned_to_the_release_budget(self):
        if not optbench.TARGET.exists():
            self.skipTest("run: python scripts/optbench.py fetch")
        tasks = optbench.tasks()
        self.assertEqual(len(tasks), 14)
        for t in tasks:
            with self.subTest(task=t["id"]):
                self.assertIn("@sha256:", t["image"])
                self.assertEqual((t["cpus"], t["memory_mb"], t["agent_seconds"]), (8, 16384, 7200))
                self.assertIn("no network access", t["instruction"].read_text())

    def test_chunks_are_lossless(self):
        text = "  First\tpart.\n\nNext café 🐝 and final\n"
        self.assertEqual("".join(d["text"] for d in setup.chunks(text, 2)), text)

    def test_ruler_document_split_preserves_original_prompt(self):
        for q in lab.load_questions(lab.QUESTIONS_DIR / "questions_benchmark_ruler_pilot.jsonl"):
            context = "".join(d["text"] for d in q["documents"])
            reconstructed = q["task"].replace("[Read the supplied source chunks.]", context)
            self.assertEqual(reconstructed, q["single_prompt"])
            # Demonstrations belong with the instructions, not the counted words.
            if "/cwe/" in q["family"]:
                self.assertNotIn("Question:", context)

    def test_musique_does_not_expose_support_labels_or_decomposition(self):
        qs = lab.load_questions(lab.QUESTIONS_DIR / "questions_benchmark_musique_pilot.jsonl")
        for q in qs:
            for d in q["documents"]:
                self.assertEqual(set(d), {"id", "title", "text"})
            self.assertNotIn("question_decomposition", q)


class PipelineTests(unittest.TestCase):
    def test_local_budget_reaches_api_without_changing_hosted_budget(self):
        local = lab.TenstorrentProvider.__new__(lab.TenstorrentProvider)
        hosted = lab.OpenAIProvider.__new__(lab.OpenAIProvider)
        response = SimpleNamespace(usage=None, choices=[SimpleNamespace(
            message=SimpleNamespace(content="done"), finish_reason="stop")])
        create = MagicMock(return_value=response)
        local.client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
        with patch.object(providers, "get_provider", side_effect=lambda name: local if name == "tenstorrent" else hosted):
            router = lab.RoleRouter({"lead": "tenstorrent", "worker": "tenstorrent", "single": "openai"}, 16384)
        router.complete("qwen", "system", "prompt", role="worker")
        self.assertEqual(create.call_args.kwargs["max_completion_tokens"], 16384)
        self.assertEqual(hosted.max_output_tokens, lab.MAX_OUTPUT_TOKENS)
        self.assertEqual(lab.TenstorrentProvider.max_output_tokens, lab.LOCAL_MAX_OUTPUT_TOKENS)
        with self.assertRaises(ValueError):
            lab.ExperimentConfig(local_max_output_tokens=0)

    @needs_benchmarks
    def test_save_resume_regrade_and_prompt_routing(self):
        q = {"id": "fixture", "type": "cross-doc", "task": "Choose the answer.", "expected": ["B"],
             "single_prompt": "Original single prompt.", "documents": [{"id": "D1", "title": "Source", "text": "Evidence"}],
             "evaluation": {"scorer": "longbench_v2", "answers": ["B"], "source_id": "private-key-metadata"}}
        calls = []

        class Provider:
            def __init__(self, *args):
                pass

            def complete(self, model, system, user, role=None):
                calls.append((role, user))
                if role == "planner":
                    return lab.LLMResponse('[{"subtask":"Read it", "documents":["D1"]}]')
                return lab.LLMResponse("The correct answer is (B)", 10, 5)

        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "test.db"
            cfg = lab.ExperimentConfig(provider="mock", swarm_sizes=[2], resume="integration")
            with patch.object(experiment, "RoleRouter", Provider):
                lab.run_experiment(cfg, [q], db_path=db)
                before = len(calls)
                lab.run_experiment(cfg, [q], db_path=db)
                self.assertEqual(len(calls), before)
            self.assertEqual(calls[0], ("single", "Original single prompt."))
            self.assertFalse(any("private-key-metadata" in prompt for _, prompt in calls))
            rows = lab.load_runs(["integration"], db)
            self.assertEqual(len(rows), 2)
            self.assertTrue(all(r["correct"] for r in rows))
            self.assertEqual(rows[0]["trace"]["evaluation"], q["evaluation"])
            self.assertEqual(rows[0]["trace"]["local_max_output_tokens"], cfg.local_max_output_tokens)
            with patch.object(storage, "DB_PATH", db):
                lab.main(["regrade"])
            self.assertTrue(all(r["correct"] for r in lab.load_runs(["integration"], db)))
            path = Path(tmp) / "questions.jsonl"
            lab.save_questions([q], path)
            self.assertEqual(lab.load_questions(path), [q])

    @needs_benchmarks
    def test_default_runner_only_previews(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "must-not-exist.db"
            run = subprocess.run([sys.executable, str(lab.ROOT / "scripts" / "run_benchmarks.py"), "--db", str(db)],
                                 capture_output=True, text=True, check=True)
            self.assertIn("Plan only", run.stdout)
            self.assertFalse(db.exists())


if __name__ == "__main__":
    unittest.main()
