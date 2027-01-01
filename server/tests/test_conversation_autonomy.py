import json
import tempfile
import unittest
from pathlib import Path

from agent.checkpoints import CheckpointStore
from agent.config import AgentConfig
from agent.planner import TaskPlanner


class CheckpointStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.data = Path(self.temp.name) / "data"
        self.store = CheckpointStore(self.data)

    def tearDown(self):
        self.temp.cleanup()

    def test_config_autonomy_defaults(self):
        cfg = AgentConfig(provider="mock", model="mock")
        self.assertTrue(cfg.auto_plan_enabled)
        self.assertEqual(cfg.auto_plan_min_steps, 3)
        self.assertEqual(cfg.plan_gate_max_retries, 3)
        self.assertEqual(cfg.auto_review_rounds, 1)
        self.assertEqual(cfg.confirmation_timeout_seconds, 120)

    def test_save_load_per_session_and_legacy_latest(self):
        payload = {"session_id": "s1", "goal": "Build site", "status": "active",
                   "plan": {"steps": [{"step_id": 1, "status": "in_progress"}]}}
        path = self.store.save("s1", payload)
        self.assertTrue(path.is_file())
        self.assertEqual(self.store.load_latest("s1")["session_id"], "s1")
        self.assertEqual(self.store.load_latest()["session_id"], "s1")
        self.assertTrue((self.data / "checkpoints" / "latest.json").is_file())

    def test_new_task_preserves_older_resumable_task(self):
        self.store.save("s1", {"session_id": "s1", "goal": "Old", "status": "active",
                               "plan": {"steps": [{"step_id": 1, "status": "pending"}]}})
        self.store.save("s2", {"session_id": "s2", "goal": "New", "status": "active",
                               "plan": {"steps": [{"step_id": 1, "status": "pending"}]}})
        resumable = self.store.list_resumable()
        self.assertEqual({r["session_id"] for r in resumable}, {"s1", "s2"})
        self.assertEqual(self.store.load_latest("s1")["goal"], "Old")

    def test_completed_task_not_resumable_but_loadable(self):
        self.store.save("done", {"session_id": "done", "goal": "Done", "status": "completed",
                                 "plan": {"steps": [{"step_id": 1, "status": "completed"}]}})
        self.assertEqual(self.store.list_resumable(), [])
        self.assertEqual(self.store.load_latest("done")["goal"], "Done")

    def test_unsafe_session_id_is_sanitized_and_roundtrips(self):
        path = self.store.save("../evil/id", {"session_id": "../evil/id", "goal": "Safe",
                                              "status": "active",
                                              "plan": {"steps": [{"step_id": 1, "status": "pending"}]}})
        self.assertEqual(path.parent, self.data / "checkpoints")
        self.assertEqual(self.store.load_latest("../evil/id")["goal"], "Safe")

    def test_missing_or_corrupt_latest_returns_none(self):
        self.assertIsNone(self.store.load_latest())
        ckpt_dir = self.data / "checkpoints"
        ckpt_dir.mkdir(parents=True, exist_ok=True)
        (ckpt_dir / "latest.json").write_text("{not json", encoding="utf-8")
        self.assertIsNone(self.store.load_latest())


class PlannerBudgetRestoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.planner = TaskPlanner(Path(self.temp.name))

    def tearDown(self):
        self.temp.cleanup()

    def test_restore_budget_preserves_tools_and_cost_and_resets_elapsed(self):
        self.planner.create_plan("goal", ["one", "two"])
        self.planner.tick_budget(elapsed_seconds=30, tool_calls=4, cost_usd=1.25)
        self.planner.restore_budget({
            "tool_calls": 4, "cost_usd": 1.25,
            "limits": {"max_seconds": 100, "max_tool_calls": 10, "max_cost_usd": 5.0},
        })
        metrics = self.planner.get_plan()["metrics"]
        self.assertEqual(metrics["tool_calls"], 4)
        self.assertEqual(metrics["cost_usd"], 1.25)
        self.assertEqual(metrics["elapsed_seconds"], 0.0)
        state = self.planner.check_budget()
        self.assertEqual(state["budget"]["max_tool_calls"], 10)
        self.assertEqual(state["used"]["tool_calls"], 4)
