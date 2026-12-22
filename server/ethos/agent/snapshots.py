"""Workspace Snapshot & Rollback Manager for safe code/file experimentation."""

from datetime import datetime, timezone
from pathlib import Path
import shutil
from typing import Any, Dict, List


class SnapshotManager:
    """Creates and restores lightweight workspace snapshots."""

    def __init__(self, workspace_dir: Path, snapshots_dir: Path) -> None:
        self.workspace_dir = workspace_dir.resolve()
        self.snapshots_dir = snapshots_dir.resolve()
        self.workspace_dir.mkdir(parents=True, exist_ok=True)
        self.snapshots_dir.mkdir(parents=True, exist_ok=True)

    def create(self, label: str = "snap") -> Dict[str, Any]:
        safe_label = "".join(c for c in label if c.isalnum() or c in ("-", "_")) or "snap"
        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
        snap_id = f"{ts}_{safe_label}"
        dest = self.snapshots_dir / snap_id
        shutil.copytree(self.workspace_dir, dest, dirs_exist_ok=True)
        return {"status": "created", "snapshot_id": snap_id}

    def list_snapshots(self) -> List[str]:
        return sorted([d.name for d in self.snapshots_dir.iterdir() if d.is_dir()])

    def rollback(self, snapshot_id: str) -> Dict[str, Any]:
        safe_id = Path(snapshot_id).name
        src = (self.snapshots_dir / safe_id).resolve()
        if not src.is_relative_to(self.snapshots_dir) or not src.is_dir():
            return {"error": f"Snapshot not found: {snapshot_id}"}
        for item in list(self.workspace_dir.iterdir()):
            if item.is_dir():
                shutil.rmtree(item)
            else:
                item.unlink()
        shutil.copytree(src, self.workspace_dir, dirs_exist_ok=True)
        return {"status": "restored", "snapshot_id": safe_id}
