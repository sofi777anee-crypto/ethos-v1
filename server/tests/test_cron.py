import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from agent.cron import CronScheduler, ScheduledJob


def _has_timezone_data():
    try:
        ZoneInfo("America/Los_Angeles")
        return True
    except ZoneInfoNotFoundError:
        return False


class CronSchedulerTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.scheduler = CronScheduler(Path(self.temp_dir.name) / "jobs.json")

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_daily_schedule_uses_selected_wall_clock_time(self):
        job = ScheduledJob(
            job_id="daily", name="Daily", prompt="do work", interval_minutes=1440,
            next_run_iso="", recurrence="daily", time="08:00", timezone="UTC",
        )
        now = datetime(2026, 12, 22, 7, 0, tzinfo=timezone.utc)
        self.assertEqual(CronScheduler._next_run_for(job, now), datetime(2026, 12, 22, 8, 0, tzinfo=timezone.utc))
        now = datetime(2026, 12, 22, 9, 0, tzinfo=timezone.utc)
        self.assertEqual(CronScheduler._next_run_for(job, now), datetime(2026, 12, 23, 8, 0, tzinfo=timezone.utc))

    @unittest.skipUnless(
        _has_timezone_data(), "timezone database is supplied by the tzdata project dependency"
    )
    def test_weekly_schedule_uses_timezone_and_weekday(self):
        job = ScheduledJob(
            job_id="weekly", name="Weekly", prompt="do work", interval_minutes=10080,
            next_run_iso="", recurrence="weekly", time="08:00", timezone="America/Los_Angeles", weekday=0,
        )
        now = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)  # Tuesday, 04:00 in Los Angeles
        self.assertEqual(CronScheduler._next_run_for(job, now), datetime(2026, 12, 28, 16, 0, tzinfo=timezone.utc))
    def test_update_toggle_delete_and_metadata_persist(self):
        job = self.scheduler.add_job("Task", "do work", recurrence="daily", time="08:00", timezone_name="UTC")
        updated = self.scheduler.update_job(job["job_id"], {"name": "Updated", "prompt": "new prompt", "enabled": False})
        self.assertEqual(updated["name"], "Updated")
        self.assertFalse(updated["enabled"])
        loaded = json.loads(self.scheduler.jobs_file.read_text(encoding="utf-8"))[0]
        self.assertEqual(loaded["prompt"], "new prompt")
        self.assertTrue(self.scheduler.delete_job(job["job_id"]))
        self.assertEqual(self.scheduler.list_jobs(), [])

    def test_due_task_runs_once_when_never_ends_is_false(self):
        job = self.scheduler.add_job("Once", "do work", run_immediately=True, never_ends=False)
        calls = []
        executed = self.scheduler.run_due_jobs(
            lambda prompt, job: calls.append(prompt) or {"output": "done", "session_id": "session123"}
        )
        self.assertEqual(calls, ["do work"])
        self.assertEqual(executed[0]["last_status"], "success")
        self.assertEqual(executed[0]["last_session_id"], "session123")
        self.assertFalse(self.scheduler.list_jobs()[0]["enabled"])
        self.assertEqual(self.scheduler.run_due_jobs(lambda prompt, job: "again"), [])

    def test_loads_legacy_job_schema(self):
        self.scheduler.jobs_file.write_text(json.dumps([{
            "job_id": "legacy", "name": "Legacy", "prompt": "old", "interval_minutes": 60,
            "next_run_iso": "2099-01-01T00:00:00+00:00",
        }]), encoding="utf-8")
        self.assertEqual(self.scheduler.list_jobs()[0]["recurrence"], "interval")


    def test_request_run_executes_paused_job_once_and_keeps_it_paused(self):
        job = self.scheduler.add_job("Paused", "run me", recurrence="daily", time="08:00")
        self.scheduler.update_job(job["job_id"], {"enabled": False, "recalculate": False})
        queued = self.scheduler.request_run(job["job_id"])
        self.assertTrue(queued["run_requested"])
        calls = []
        executed = self.scheduler.run_due_jobs(lambda prompt, payload: calls.append(prompt) or {"output": "ok"})
        self.assertEqual(calls, ["run me"])
        self.assertEqual(executed[0]["last_status"], "success")
        self.assertFalse(executed[0]["enabled"])
        self.assertEqual(self.scheduler.run_due_jobs(lambda prompt, payload: calls.append(prompt)), [])
        self.assertEqual(len(calls), 1)

    def test_corrupt_jobs_file_is_tolerated(self):
        self.scheduler.jobs_file.write_text("{not valid json", encoding="utf-8")
        self.assertEqual(self.scheduler.list_jobs(), [])
        added = self.scheduler.add_job("Recovered", "do work")
        self.assertEqual(len(self.scheduler.list_jobs()), 1)
        self.assertTrue(added["job_id"])

    def test_invalid_next_run_and_bad_rows_are_repaired(self):
        self.scheduler.jobs_file.write_text(json.dumps([
            "bad-row",
            {"job_id": "a", "name": "One", "prompt": "p", "interval_minutes": "nope"},
            {"job_id": "b", "name": "Two", "prompt": "p", "interval_minutes": 15, "next_run_iso": "bad-date"},
        ]), encoding="utf-8")
        jobs = self.scheduler.list_jobs()
        self.assertEqual([job["job_id"] for job in jobs], ["b"])
        datetime.fromisoformat(jobs[0]["next_run_iso"])
        self.assertEqual(jobs[0]["next_run_iso"] != "bad-date", True)

    def test_save_is_atomic_and_leaves_no_temp_files(self):
        self.scheduler.add_job("Atomic", "x")
        leftovers = [p.name for p in self.scheduler.jobs_file.parent.iterdir() if p.name.endswith(".tmp")]
        self.assertEqual(leftovers, [])


if __name__ == "__main__":
    unittest.main()
