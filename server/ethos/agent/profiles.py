"""Multi-profile isolation and API credential pool with rate-limit cooldown rotation."""

from dataclasses import dataclass, field
import json
from pathlib import Path
import time
from typing import Dict, List, Optional


@dataclass
class CredentialEntry:
    key: str
    cooldown_until: float = 0.0
    failures: int = 0


class CredentialPool:
    """Manages multiple API keys per provider with automatic cooldown & rotation."""

    def __init__(self, keys: Optional[List[str]] = None, cooldown_seconds: int = 60) -> None:
        self.cooldown_seconds = cooldown_seconds
        self._entries: List[CredentialEntry] = [
            CredentialEntry(key=k.strip()) for k in (keys or []) if k and k.strip()
        ]
        self._idx = 0

    def add_key(self, key: str) -> None:
        cleaned = key.strip()
        if cleaned and all(e.key != cleaned for e in self._entries):
            self._entries.append(CredentialEntry(key=cleaned))

    def get_active_key(self) -> str:
        if not self._entries:
            return ""
        now = time.monotonic()
        n = len(self._entries)
        for offset in range(n):
            candidate = self._entries[(self._idx + offset) % n]
            if candidate.cooldown_until <= now:
                self._idx = (self._idx + offset + 1) % n
                return candidate.key
        # All in cooldown: pick the one expiring soonest
        soonest = min(self._entries, key=lambda e: e.cooldown_until)
        return soonest.key

    def report_failure(self, key: str, is_rate_limit: bool = True) -> None:
        now = time.monotonic()
        for entry in self._entries:
            if entry.key == key:
                entry.failures += 1
                if is_rate_limit:
                    entry.cooldown_until = now + self.cooldown_seconds
                break

    def size(self) -> int:
        return len(self._entries)


@dataclass
class ProfileManager:
    """Isolates workspace, memories, skills, sessions, and config per named profile."""

    root_dir: Path

    def get_profile_paths(self, profile_name: str = "default") -> Dict[str, Path]:
        safe = "".join(c for c in profile_name.strip() if c.isalnum() or c in ("-", "_")) or "default"
        if safe == "default":
            base = self.root_dir
        else:
            base = self.root_dir / "profiles" / safe
        return {
            "data_dir": base / "data",
            "workspace_dir": base / "workspace",
            "config_file": base / "profile.json",
        }

    def list_profiles(self) -> List[str]:
        names = ["default"]
        profiles_dir = self.root_dir / "profiles"
        if profiles_dir.is_dir():
            for d in sorted(profiles_dir.iterdir()):
                if d.is_dir():
                    names.append(d.name)
        return names

    def save_profile_metadata(self, profile_name: str, metadata: Dict[str, object]) -> Path:
        paths = self.get_profile_paths(profile_name)
        paths["config_file"].parent.mkdir(parents=True, exist_ok=True)
        paths["config_file"].write_text(
            json.dumps(metadata, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return paths["config_file"]
