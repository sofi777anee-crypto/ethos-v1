"""Structured Event Bus & JSONL Execution Trace Logger (Manus-style observability)."""

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any, Callable, Dict, List


@dataclass
class AgentEvent:
    event_type: str
    session_id: str
    payload: Dict[str, Any] = field(default_factory=dict)
    timestamp: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )


class EventBus:
    """Emits typed execution events to subscribers and persists JSONL traces."""

    def __init__(self, traces_dir: Path, session_id: str) -> None:
        self.traces_dir = traces_dir.resolve()
        self.traces_dir.mkdir(parents=True, exist_ok=True)
        self.session_id = session_id
        self.trace_file = self.traces_dir / f"{session_id}.jsonl"
        self._subscribers: List[Callable[[AgentEvent], None]] = []
        self._events: List[AgentEvent] = []

    def subscribe(self, fn: Callable[[AgentEvent], None]) -> Callable[[], None]:
        self._subscribers.append(fn)
        def unsubscribe() -> None:
            if fn in self._subscribers:
                self._subscribers.remove(fn)
        return unsubscribe

    def emit(self, event_type: str, **payload: Any) -> AgentEvent:
        evt = AgentEvent(event_type=event_type, session_id=self.session_id, payload=payload)
        self._events.append(evt)
        with self.trace_file.open("a", encoding="utf-8") as f:
            f.write(json.dumps(asdict(evt), ensure_ascii=False, default=str) + "\n")
        for sub in list(self._subscribers):
            try:
                sub(evt)
            except Exception:
                pass
        return evt

    def get_events(self) -> List[Dict[str, Any]]:
        return [asdict(e) for e in self._events]
