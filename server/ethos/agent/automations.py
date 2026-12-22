"""Event-Driven Automations Engine (Phase 4): reactive rules triggered by webhooks, file events, or agent events."""

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
import threading
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
import uuid


@dataclass
class AutomationRule:
    rule_id: str
    name: str
    event_type: str
    prompt_template: str
    filter_contains: str = ""
    enabled: bool = True
    run_count: int = 0
    last_triggered_iso: str = ""
    last_status: str = "idle"
    last_result_preview: str = ""


class EventAutomationEngine:
    """Persists event-driven automation rules in automations.json and executes matching triggers."""

    def __init__(self, rules_file: Path) -> None:
        self.rules_file = rules_file.resolve()
        self.rules_file.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        if not self.rules_file.exists():
            self.rules_file.write_text("[]", encoding="utf-8")

    def _load(self) -> List[AutomationRule]:
        raw = json.loads(self.rules_file.read_text(encoding="utf-8"))
        return [AutomationRule(**item) for item in raw]

    def _save(self, rules: List[AutomationRule]) -> None:
        self.rules_file.write_text(
            json.dumps([asdict(r) for r in rules], ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def add_rule(
        self,
        name: str,
        event_type: str,
        prompt_template: str,
        filter_contains: str = "",
        enabled: bool = True,
    ) -> Dict[str, Any]:
        with self._lock:
            rules = self._load()
            rule = AutomationRule(
                rule_id=uuid.uuid4().hex[:8],
                name=name.strip() or "Unnamed Automation",
                event_type=(event_type or "custom").strip(),
                prompt_template=prompt_template.strip(),
                filter_contains=(filter_contains or "").strip(),
                enabled=bool(enabled),
            )
            rules.append(rule)
            self._save(rules)
            return asdict(rule)

    def list_rules(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [asdict(r) for r in self._load()]

    def toggle_rule(self, rule_id: str, enabled: bool) -> Optional[Dict[str, Any]]:
        with self._lock:
                rules = self._load()
                for r in rules:
                    if r.rule_id == rule_id:
                        r.enabled = bool(enabled)
                        self._save(rules)
                        return asdict(r)
                return None

    def delete_rule(self, rule_id: str) -> bool:
        with self._lock:
            rules = self._load()
            filtered = [r for r in rules if r.rule_id != rule_id]
            if len(filtered) == len(rules):
                return False
            self._save(filtered)
            return True

    def trigger_event(
        self,
        event_type: str,
        payload: Optional[Dict[str, Any]],
        runner_fn: Callable[[str], str],
    ) -> List[Dict[str, Any]]:
        with self._lock:
            rules = self._load()
            ev_type = (event_type or "").strip()
            payload_dict = payload or {}
            payload_str = json.dumps(payload_dict, ensure_ascii=False, default=str)
            now_iso = datetime.now(timezone.utc).isoformat()
            executed: List[Dict[str, Any]] = []

            for rule in rules:
                if not rule.enabled:
                    continue
                if rule.event_type != "*" and rule.event_type != ev_type:
                    continue
                if rule.filter_contains and rule.filter_contains.lower() not in payload_str.lower():
                    continue

                prompt = rule.prompt_template
                if "{event_type}" in prompt:
                    prompt = prompt.replace("{event_type}", ev_type)
                if "{payload}" in prompt:
                    prompt = prompt.replace("{payload}", payload_str)
                if "{event_type}" not in rule.prompt_template and "{payload}" not in rule.prompt_template:
                    prompt = f"{prompt}\n\n[Event: {ev_type}]\n{payload_str}"

                try:
                    out = runner_fn(prompt)
                    rule.last_status = "success"
                    rule.last_result_preview = str(out)[:300]
                except Exception as exc:
                    rule.last_status = f"error: {exc}"
                    rule.last_result_preview = ""
                rule.run_count += 1
                rule.last_triggered_iso = now_iso
                executed.append(asdict(rule))

            if executed:
                self._save(rules)
            return executed
