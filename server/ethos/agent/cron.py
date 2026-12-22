"""Built-in Cron / Scheduled Automations for unattended agent tasks."""

from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
import json
import sys
import threading
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
import uuid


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


class CronScheduler:
    """Persists scheduled agent jobs in jobs.json and executes due jobs."""

    def __init__(self, jobs_file: Path) -> None:
        self.jobs_file = jobs_file.resolve()
        self.jobs_file.parent.mkdir(parents=True, exist_ok=True)
        if not self.jobs_file.exists():
            self.jobs_file.write_text("[]", encoding="utf-8")

    def _load(self) -> List[ScheduledJob]:
        raw = json.loads(self.jobs_file.read_text(encoding="utf-8"))
        return [ScheduledJob(**item) for item in raw]

    def _save(self, jobs: List[ScheduledJob]) -> None:
        self.jobs_file.write_text(
            json.dumps([asdict(j) for j in jobs], ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def add_job(self, name: str, prompt: str, interval_minutes: int = 60, run_immediately: bool = False) -> Dict[str, Any]:
        jobs = self._load()
        now = datetime.now(timezone.utc)
        next_run = now if run_immediately else now + timedelta(minutes=max(1, interval_minutes))
        job = ScheduledJob(
            job_id=uuid.uuid4().hex[:8],
            name=name.strip(),
            prompt=prompt.strip(),
            interval_minutes=max(1, interval_minutes),
            next_run_iso=next_run.isoformat(),
        )
        jobs.append(job)
        self._save(jobs)
        return asdict(job)

    def list_jobs(self) -> List[Dict[str, Any]]:
        return [asdict(j) for j in self._load()]

    def run_due_jobs(self, runner_fn: Callable[[str], str]) -> List[Dict[str, Any]]:
        jobs = self._load()
        now = datetime.now(timezone.utc)
        executed: List[Dict[str, Any]] = []

        for job in jobs:
            if not job.enabled:
                continue
            due_at = datetime.fromisoformat(job.next_run_iso)
            if due_at <= now:
                try:
                    output = runner_fn(job.prompt)
                    job.last_status = "success"
                    job.last_result_preview = output[:300]
                except Exception as exc:
                    job.last_status = f"error: {exc}"
                    job.last_result_preview = ""
                job.next_run_iso = (now + timedelta(minutes=job.interval_minutes)).isoformat()
                executed.append(asdict(job))

        self._save(jobs)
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
