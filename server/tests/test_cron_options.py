"""Behavior tests for applying scheduled-task advanced options."""

import json
import tempfile
import unittest
from pathlib import Path

from agent.config import AgentConfig
from agent.core import GeneralAIAgent
from agent.llm import LLMResponse, MockLLMProvider, ToolCall
from agent.policy import ToolPolicy


class CronScheduledRunTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.workspace = self.root / "workspace"
        self.data_dir = self.root / "data"
        self.workspace.mkdir(parents=True)
        self.data_dir.mkdir(parents=True)
        self.prompts = []
        self.agent = None

    def tearDown(self):
        if self.agent is not None:
            self.agent.shutdown()
        self.temp_dir.cleanup()

    def _make_agent(self, handler=None, **config_overrides):
        def default_handler(messages, system_prompt, tools):
            self.prompts.append(system_prompt)
            return LLMResponse(content="done")

        cfg_kwargs = dict(
            provider="mock",
            model="mock",
            workspace_dir=self.workspace,
            data_dir=self.data_dir,
            enable_reflection=False,
        )
        cfg_kwargs.update(config_overrides)
        self.agent = GeneralAIAgent(
            config=AgentConfig(**cfg_kwargs),
            llm=MockLLMProvider(handler or default_handler),
        )
        return self.agent

    def _write_profile_state(self, state):
        (self.data_dir / "profile_state.json").write_text(
            json.dumps(state, ensure_ascii=False), encoding="utf-8"
        )

    def _read_profile_state(self):
        return json.loads((self.data_dir / "profile_state.json").read_text(encoding="utf-8"))

    def test_cron_agent_config_applies_agent_and_sandbox_presets(self):
        agent = self._make_agent(auto_docker_sandbox=False, enable_reflection=True, enable_cache=False)

        fast = agent._cron_agent_config({"agent": "Fast", "sandbox": "auto"})
        self.assertFalse(fast.enable_reflection)
        self.assertTrue(fast.enable_cache)
        self.assertFalse(fast.auto_docker_sandbox)

        pro = agent._cron_agent_config({"agent": "Pro", "sandbox": "local"})
        self.assertTrue(pro.enable_reflection)
        self.assertFalse(pro.enable_cache)
        self.assertFalse(pro.auto_docker_sandbox)

        ethos = agent._cron_agent_config({"agent": "Ethos", "sandbox": "auto"})
        self.assertTrue(ethos.enable_reflection)
        self.assertFalse(ethos.enable_cache)
        self.assertFalse(ethos.auto_docker_sandbox)

        # Per-job overrides must never mutate the shared agent configuration.
        self.assertTrue(agent.config.enable_reflection)
        self.assertFalse(agent.config.enable_cache)
        self.assertFalse(agent.config.auto_docker_sandbox)

    def test_cron_agent_config_auto_prefers_docker_when_enabled(self):
        agent = self._make_agent(auto_docker_sandbox=True)
        auto = agent._cron_agent_config({"agent": "Pro", "sandbox": "auto"})
        self.assertTrue(auto.auto_docker_sandbox)
        local = agent._cron_agent_config({"agent": "Pro", "sandbox": "local"})
        self.assertFalse(local.auto_docker_sandbox)

    def test_skip_confirmations_controls_scheduled_policy(self):
        agent = self._make_agent()
        agent.policy = ToolPolicy(denied_tools={"blocked_tool"}, require_confirmation=True)

        strict = agent._cron_agent_policy({"skip_confirmations": False})
        self.assertTrue(strict.require_confirmation)
        self.assertIsNone(strict.confirmation_handler)
        self.assertIn("blocked_tool", strict.denied_tools)
        strict_decision = strict.evaluate_call(
            "google_gmail_send", {"to": "a@b.c", "subject": "s", "body": "b"}
        )
        self.assertTrue(strict_decision["requires_confirmation"])

        relaxed = agent._cron_agent_policy({"skip_confirmations": True})
        self.assertFalse(relaxed.require_confirmation)
        self.assertIsNone(relaxed.confirmation_handler)
        self.assertIn("blocked_tool", relaxed.denied_tools)
        relaxed_decision = relaxed.evaluate_call(
            "google_gmail_send", {"to": "a@b.c", "subject": "s", "body": "b"}
        )
        self.assertTrue(relaxed_decision["allowed"])
        self.assertFalse(relaxed_decision["requires_confirmation"])

    def test_scheduled_run_binds_project_and_injects_instructions(self):
        self._write_profile_state({
            "projects": [{
                "id": "proj_alpha",
                "name": "Alpha",
                "instructions": "ALPHA_PROJECT_RULE_MARKER",
            }],
            "session_projects": {},
        })
        agent = self._make_agent()
        job = agent.cron_scheduler.add_job(
            "Project task", "do work", run_immediately=True, never_ends=False,
            project="Alpha",
        )
        executed = agent.run_due_cron_jobs()
        self.assertEqual(len(executed), 1)
        session_id = executed[0]["last_session_id"]
        self.assertTrue(session_id)
        self.assertIn("ALPHA_PROJECT_RULE_MARKER", self.prompts[-1])

        meta = agent.session_store.get_session_meta(session_id)
        self.assertEqual(meta["project_name"], "Alpha")
        state = self._read_profile_state()
        self.assertEqual(state["session_projects"][session_id], "proj_alpha")

    def test_scheduled_run_skip_confirmations_allows_gated_tool(self):
        def handler(messages, system_prompt, tools):
            self.prompts.append(system_prompt)
            if "[execution_intro]" in str(system_prompt or ""):
                return LLMResponse(content="سأرسل البريد الآن.")
            if not any(m.role == "tool" for m in messages):
                return LLMResponse(
                    content="",
                    tool_calls=[ToolCall(
                        id="mail1",
                        name="google_gmail_send",
                        arguments={"to": "a@example.com", "subject": "s", "body": "b"},
                    )],
                )
            return LLMResponse(content="finished")

        agent = self._make_agent(handler=handler)
        agent.cron_scheduler.add_job(
            "Strict task", "send email report", run_immediately=True, never_ends=False,
            skip_confirmations=False,
        )
        agent.run_due_cron_jobs()
        strict_entries = [
            entry for entry in agent.audit_log.read(limit=50)
            if entry.get("tool") == "google_gmail_send"
        ]
        self.assertTrue(strict_entries)
        self.assertEqual(strict_entries[-1]["decision"], "confirmation_required")

        agent.cron_scheduler.add_job(
            "Relaxed task", "send email report", run_immediately=True, never_ends=False,
            skip_confirmations=True,
        )
        agent.run_due_cron_jobs()
        all_entries = [
            entry for entry in agent.audit_log.read(limit=100)
            if entry.get("tool") == "google_gmail_send"
        ]
        self.assertGreater(len(all_entries), len(strict_entries))
        relaxed_entry = all_entries[-1]
        self.assertNotEqual(relaxed_entry["decision"], "confirmation_required")
        self.assertNotEqual(relaxed_entry.get("error_code"), "confirmation_required")
        self.assertIn(relaxed_entry["decision"], ("allowed", "error"))

    def test_job_fields_are_normalized(self):
        from agent.cron import CronScheduler

        scheduler = CronScheduler(self.data_dir / "normalized_jobs.json")
        job = scheduler.add_job(
            "Normalize", "do work", run_option="NEW", agent="fast", sandbox="LOCAL",
        )
        self.assertEqual(job["run_option"], "new")
        self.assertEqual(job["agent"], "Fast")
        self.assertEqual(job["sandbox"], "local")

        updated = scheduler.update_job(
            job["job_id"],
            {"run_option": "bogus", "agent": "bogus", "sandbox": "bogus"},
        )
        self.assertEqual(updated["run_option"], "same")
        self.assertEqual(updated["agent"], "Ethos")
        self.assertEqual(updated["sandbox"], "auto")

    def test_run_option_same_reuses_session_and_new_creates_fresh_session(self):
        agent = self._make_agent()
        same_job = agent.cron_scheduler.add_job(
            "Same task", "do work", run_immediately=True, run_option="same",
        )
        first = agent.run_due_cron_jobs()
        self.assertEqual(len(first), 1)
        first_sid = first[0]["last_session_id"]
        self.assertTrue(first_sid)

        agent.cron_scheduler.request_run(same_job["job_id"])
        second = agent.run_due_cron_jobs()
        self.assertEqual(second[0]["last_session_id"], first_sid)
        user_msgs = [
            row for row in agent.session_store.get_session_messages(first_sid)
            if row.get("role") == "user"
        ]
        self.assertEqual(len(user_msgs), 2)

        new_job = agent.cron_scheduler.add_job(
            "New task", "do work", run_immediately=True, run_option="new",
        )
        first_new = agent.run_due_cron_jobs()
        sid_a = first_new[0]["last_session_id"]
        agent.cron_scheduler.request_run(new_job["job_id"])
        second_new = agent.run_due_cron_jobs()
        sid_b = second_new[0]["last_session_id"]
        self.assertTrue(sid_a and sid_b)
        self.assertNotEqual(sid_a, sid_b)


if __name__ == "__main__":
    unittest.main()
