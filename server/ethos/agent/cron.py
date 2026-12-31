"""Built-in Cron / Scheduled Automations for unattended agent tasks."""

from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
import json
import os
import sys
import threading
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
import uuid
from zoneinfo import ZoneInfo


@dataclass
class ScheduledJob:
    job_id: str
    name: str
    prompt: str
    interval_minutes: int
    next_run_iso: str
    enabled: bool = True
    last_status: str = "pending"
    last_result_preview: str = ""
    recurrence: str = "interval"
    time: str = ""
    timezone: str = "UTC"
    weekday: int = -1
    never_ends: bool = True
    skip_confirmations: bool = False
    project: str = ""
    run_option: str = "same"
    agent: str = "Ethos"
    sandbox: str = "auto"
    last_session_id: str = ""
    run_requested: bool = False


class CronScheduler:
    """Persists scheduled agent jobs in jobs.json and executes due jobs."""

    def __init__(self, jobs_file: Path) -> None:
        self.jobs_file = jobs_file.resolve()
        self._lock = threading.RLock()
        self.jobs_file.parent.mkdir(parents=True, exist_ok=True)
        if not self.jobs_file.exists():
            self.jobs_file.write_text("[]", encoding="utf-8")

    @staticmethod
    def _job_from_dict(item: Dict[str, Any]) -> ScheduledJob:
        """Load old jobs while tolerating fields added by newer clients."""
        fields = {field for field in ScheduledJob.__dataclass_fields__}
        values = {key: value for key, value in item.items() if key in fields}
        values.setdefault("recurrence", "interval")
        values.setdefault("time", "")
        values.setdefault("timezone", "UTC")
        values.setdefault("weekday", -1)
        values["interval_minutes"] = max(1, int(values.get("interval_minutes", 60)))
        values["weekday"] = int(values.get("weekday", -1))
        values["run_option"] = CronScheduler._normalized_run_option(values.get("run_option"))
        values["agent"] = CronScheduler._normalized_agent(values.get("agent"))
        values["sandbox"] = CronScheduler._normalized_sandbox(values.get("sandbox"))
        return ScheduledJob(**values)

    def _load(self) -> List[ScheduledJob]:
        try:
            raw = json.loads(self.jobs_file.read_text(encoding="utf-8"))
        except (FileNotFoundError, OSError, json.JSONDecodeError, ValueError):
            return []
        if isinstance(raw, dict):
            raw = raw.get("jobs", [])
        if not isinstance(raw, list):
            return []
        jobs: List[ScheduledJob] = []
        now = datetime.now(timezone.utc)
        for item in raw:
            if not isinstance(item, dict):
                continue
            try:
                job = self._job_from_dict(item)
            except (TypeError, ValueError):
                continue
            try:
                datetime.fromisoformat(job.next_run_iso)
            except (TypeError, ValueError):
                job.next_run_iso = self._next_run_for(job, now).isoformat()
            jobs.append(job)
        return jobs

    def _save(self, jobs: List[ScheduledJob]) -> None:
        payload = json.dumps([asdict(j) for j in jobs], ensure_ascii=False, indent=2)
        temporary = self.jobs_file.with_name(
            f".{self.jobs_file.name}.{uuid.uuid4().hex}.tmp"
        )
        try:
            temporary.write_text(payload, encoding="utf-8")
            os.replace(temporary, self.jobs_file)
        finally:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass

    @staticmethod
    def _normalized_recurrence(value: str) -> str:
        value = str(value or "interval").strip().lower()
        return value if value in {"hourly", "daily", "weekly", "interval"} else "daily"

    @staticmethod
    def _normalized_run_option(value: Any) -> str:
        value = str(value or "same").strip().lower()
        return value if value in {"same", "new"} else "same"

    @staticmethod
    def _normalized_agent(value: Any) -> str:
        value = str(value or "Ethos").strip().lower()
        return {"ethos": "Ethos", "fast": "Fast", "pro": "Pro"}.get(value, "Ethos")

    @staticmethod
    def _normalized_sandbox(value: Any) -> str:
        value = str(value or "auto").strip().lower()
        return value if value in {"auto", "local"} else "auto"

    @staticmethod
    def _clock(value: str) -> tuple[int, int]:
        try:
            hour, minute = (int(part) for part in str(value or "08:00").split(":", 1))
            if 0 <= hour <= 23 and 0 <= minute <= 59:
                return hour, minute
        except (TypeError, ValueError):
            pass
        return 8, 0

    @classmethod
    def _next_run_for(cls, job: ScheduledJob, now: datetime) -> datetime:
        recurrence = cls._normalized_recurrence(job.recurrence)
        if recurrence == "interval":
            return now + timedelta(minutes=max(1, job.interval_minutes))
        try:
            local_now = now.astimezone(ZoneInfo(job.timezone or "UTC"))
        except (KeyError, ValueError):
            job.timezone = "UTC"
            local_now = now.astimezone(timezone.utc)
        hour, minute = cls._clock(job.time)
        candidate = local_now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if recurrence == "hourly":
            if candidate <= local_now:
                candidate += timedelta(hours=1)
        elif recurrence == "daily":
            if candidate <= local_now:
                candidate += timedelta(days=1)
        else:
            weekday = job.weekday if 0 <= job.weekday <= 6 else local_now.weekday()
            candidate += timedelta(days=(weekday - local_now.weekday()) % 7)
            if candidate <= local_now:
                candidate += timedelta(days=7)
        return candidate.astimezone(timezone.utc)

    def _save_locked(self, jobs: List[ScheduledJob]) -> None:
        self._save(jobs)

    def add_job(
        self,
        name: str,
        prompt: str,
        interval_minutes: int = 60,
        run_immediately: bool = False,
        recurrence: str = "interval",
        time: str = "",
        timezone_name: str = "UTC",
        weekday: int = -1,
        never_ends: bool = True,
        skip_confirmations: bool = False,
        project: str = "",
        run_option: str = "same",
        agent: str = "Ethos",
        sandbox: str = "auto",
    ) -> Dict[str, Any]:
        recurrence = self._normalized_recurrence(recurrence)
        try:
            ZoneInfo(timezone_name or "UTC")
        except (KeyError, ValueError):
            timezone_name = "UTC"
        try:
            weekday = int(weekday)
        except (TypeError, ValueError):
            weekday = -1
        weekday = weekday if 0 <= weekday <= 6 else -1
        interval_minutes = max(1, int(interval_minutes))
        run_option = self._normalized_run_option(run_option)
        agent = self._normalized_agent(agent)
        sandbox = self._normalized_sandbox(sandbox)
        with self._lock:
            jobs = self._load()
            now = datetime.now(timezone.utc)
            job = ScheduledJob(
                job_id=uuid.uuid4().hex[:8],
                name=name.strip() or "Scheduled task",
                prompt=prompt.strip(),
                interval_minutes=interval_minutes,
                next_run_iso=now.isoformat(),
                recurrence=recurrence,
                time=time or "08:00",
                timezone=timezone_name or "UTC",
                weekday=weekday,
                never_ends=bool(never_ends),
                skip_confirmations=bool(skip_confirmations),
                project=str(project or ""),
                run_option=str(run_option or "same"),
                agent=str(agent or "Ethos"),
                sandbox=str(sandbox or "auto"),
            )
            if not run_immediately:
                job.next_run_iso = self._next_run_for(job, now).isoformat()
            jobs.append(job)
            self._save_locked(jobs)
            return asdict(job)

    def list_jobs(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [asdict(j) for j in self._load()]

    def update_job(self, job_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        with self._lock:
            jobs = self._load()
            job = next((item for item in jobs if item.job_id == job_id), None)
            if job is None:
                return None
            if "name" in updates:
                job.name = str(updates["name"]).strip() or job.name
            if "prompt" in updates:
                prompt = str(updates["prompt"]).strip()
                if prompt:
                    job.prompt = prompt
            if "interval_minutes" in updates and updates["interval_minutes"] is not None:
                job.interval_minutes = max(1, int(updates["interval_minutes"]))
            if "recurrence" in updates:
                job.recurrence = self._normalized_recurrence(updates["recurrence"])
            if "time" in updates:
                job.time = str(updates["time"] or "08:00")
            if "timezone" in updates:
                try:
                    ZoneInfo(str(updates["timezone"] or "UTC"))
                    job.timezone = str(updates["timezone"] or "UTC")
                except (KeyError, ValueError):
                    job.timezone = "UTC"
            if "weekday" in updates:
                try:
                    weekday = int(updates["weekday"])
                    job.weekday = weekday if 0 <= weekday <= 6 else -1
                except (TypeError, ValueError):
                    job.weekday = -1
            if "enabled" in updates:
                job.enabled = bool(updates["enabled"])
            for field in ("never_ends", "skip_confirmations"):
                if field in updates:
                    setattr(job, field, bool(updates[field]))
            if "project" in updates:
                job.project = str(updates["project"] or "")
            if "run_option" in updates:
                job.run_option = self._normalized_run_option(updates["run_option"])
            if "agent" in updates:
                job.agent = self._normalized_agent(updates["agent"])
            if "sandbox" in updates:
                job.sandbox = self._normalized_sandbox(updates["sandbox"])
            if "recalculate" not in updates or bool(updates.get("recalculate", True)):
                job.next_run_iso = self._next_run_for(job, datetime.now(timezone.utc)).isoformat()
            self._save_locked(jobs)
            return asdict(job)

    def delete_job(self, job_id: str) -> bool:
        with self._lock:
            jobs = self._load()
            remaining = [job for job in jobs if job.job_id != job_id]
            if len(remaining) == len(jobs):
                return False
            self._save_locked(remaining)
            return True

    def request_run(self, job_id: str) -> Optional[Dict[str, Any]]:
        """Queue a job to run on the next worker tick, even if it is paused."""
        with self._lock:
            jobs = self._load()
            job = next((item for item in jobs if item.job_id == job_id), None)
            if job is None:
                return None
            job.run_requested = True
            self._save_locked(jobs)
            return asdict(job)

    @staticmethod
    def _job_due(item: ScheduledJob, now: datetime) -> bool:
        if item.run_requested:
            return True
        if not item.enabled:
            return False
        try:
            return datetime.fromisoformat(item.next_run_iso) <= now
        except (TypeError, ValueError):
            return True

    def run_due_jobs(self, runner_fn: Callable[[str, Dict[str, Any]], Any]) -> List[Dict[str, Any]]:
        executed: List[Dict[str, Any]] = []
        while True:
            with self._lock:
                jobs = self._load()
                now = datetime.now(timezone.utc)
                job = next((item for item in jobs if self._job_due(item, now)), None)
                if job is None:
                    break
                was_requested = job.run_requested
                job.run_requested = False
                job.next_run_iso = self._next_run_for(job, now).isoformat()
                job.last_status = "running"
                self._save_locked(jobs)
                job_id = job.job_id
                prompt = job.prompt
                job_payload = asdict(job)
            try:
                run_result = runner_fn(prompt, job_payload)
                if isinstance(run_result, dict):
                    output = run_result.get("output", "")
                    session_id = str(run_result.get("session_id") or "")
                    failure = str(run_result.get("error") or "")
                else:
                    output = run_result
                    session_id = ""
                    failure = ""
                status = f"error: {failure}" if failure else "success"
                preview = str(output)[:300]
            except Exception as exc:
                status = f"error: {exc}"
                preview = ""
                session_id = ""
            with self._lock:
                jobs = self._load()
                updated = next((item for item in jobs if item.job_id == job_id), None)
                if updated is not None:
                    updated.last_status = status
                    updated.last_result_preview = preview
                    updated.last_session_id = session_id
                    if not updated.never_ends and updated.enabled:
                        updated.enabled = False
                    executed.append(asdict(updated))
                    self._save_locked(jobs)
        return executed


class CronWorker:
    """Background daemon thread that periodically executes due scheduled jobs."""

    def __init__(self, runner_fn: Callable[[], List[Dict[str, Any]]], poll_seconds: float = 30.0) -> None:
        self._runner_fn = runner_fn
        self.poll_seconds = max(0.05, float(poll_seconds))
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="cron-worker")
        self._thread.start()

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self._runner_fn()
            except FileNotFoundError:
                break
            except Exception as exc:
                print(f"[CronWorker] error: {exc}", file=sys.stderr)
            self._stop_event.wait(self.poll_seconds)

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.0)
