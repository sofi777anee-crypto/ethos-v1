"""Design Canvas Studio Manager (Phase 7): interactive vector/UI board builder & SVG/HTML exporter."""

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import html as _html
import json
import threading
from pathlib import Path
import re
from typing import Any, Dict, List, Optional
import uuid


@dataclass
class DesignCanvas:
    canvas_id: str
    name: str
    width: int = 1200
    height: int = 800
    background: str = "#0f172a"
    elements: List[Dict[str, Any]] = field(default_factory=list)
    created_at: str = ""
    updated_at: str = ""


class DesignCanvasManager:
    """Manages interactive design boards in design_canvases.json and exports SVG/HTML to workspace/designs."""

    def __init__(self, workspace_dir: Path, data_dir: Path) -> None:
        self.workspace_dir = workspace_dir.resolve()
        self.data_dir = data_dir.resolve()
        self.designs_dir = (self.workspace_dir / "designs").resolve()
        self.store_file = (self.data_dir / "design_canvases.json").resolve()
        self.designs_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.store_file.parent.mkdir(parents=True, exist_ok=True)
        if not self.store_file.exists():
            self.store_file.write_text("[]", encoding="utf-8")

    def _load(self) -> List[DesignCanvas]:
        raw = json.loads(self.store_file.read_text(encoding="utf-8"))
        return [DesignCanvas(**item) for item in raw]

    def _save(self, canvases: List[DesignCanvas]) -> None:
        self.store_file.write_text(
            json.dumps([asdict(c) for c in canvases], ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def create_canvas(
        self,
        name: str,
        width: int = 1200,
        height: int = 800,
        background: str = "#0f172a",
    ) -> Dict[str, Any]:
        with self._lock:
            now = datetime.now(timezone.utc).isoformat()
            canvas = DesignCanvas(
                canvas_id=uuid.uuid4().hex[:8],
                name=(name or "Untitled Design").strip(),
                width=max(100, min(int(width or 1200), 4096)),
                height=max(100, min(int(height or 800), 4096)),
                background=(background or "#0f172a").strip(),
                elements=[],
                created_at=now,
                updated_at=now,
            )
            canvases = self._load()
            canvases.append(canvas)
            self._save(canvases)
            return asdict(canvas)

    def list_canvases(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [asdict(c) for c in self._load()]

    def get_canvas(self, canvas_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
                for c in self._load():
                    if c.canvas_id == canvas_id:
                        return asdict(c)
                return None

    def delete_canvas(self, canvas_id: str) -> bool:
        with self._lock:
            canvases = self._load()
            filtered = [c for c in canvases if c.canvas_id != canvas_id]
            if len(filtered) == len(canvases):
                return False
            self._save(filtered)
            return True

    def upsert_element(self, canvas_id: str, element: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        with self._lock:
            canvases = self._load()
            for c in canvases:
                if c.canvas_id == canvas_id:
                    el = dict(element or {})
                    el_id = str(el.get("id") or uuid.uuid4().hex[:8]).strip()
                    norm = {
                        "id": el_id,
                        "type": str(el.get("type") or "rect").strip().lower(),
                        "x": int(el.get("x", 80)),
                        "y": int(el.get("y", 80)),
                        "w": max(10, int(el.get("w", 240))),
                        "h": max(10, int(el.get("h", 120))),
                        "text": str(el.get("text", "")),
                        "fill": str(el.get("fill", "#1e293b")),
                        "stroke": str(el.get("stroke", "#38bdf8")),
                        "color": str(el.get("color", "#f8fafc")),
                        "fontSize": max(8, int(el.get("fontSize", 20))),
                        "rx": max(0, int(el.get("rx", 12))),
                    }
                    idx = next((i for i, existing in enumerate(c.elements) if existing.get("id") == el_id), None)
                    if idx is not None:
                        c.elements[idx] = norm
                    else:
                        c.elements.append(norm)
                    c.updated_at = datetime.now(timezone.utc).isoformat()
                    self._save(canvases)
                    return norm
            return None

    def delete_element(self, canvas_id: str, element_id: str) -> bool:
        with self._lock:
            canvases = self._load()
            for c in canvases:
                if c.canvas_id == canvas_id:
                    before = len(c.elements)
                    c.elements = [el for el in c.elements if el.get("id") != element_id]
                    if len(c.elements) == before:
                        return False
                    c.updated_at = datetime.now(timezone.utc).isoformat()
                    self._save(canvases)
                    return True
            return False

    def render_svg(self, canvas_id: str) -> Optional[str]:
        c = self.get_canvas(canvas_id)
        if not c:
            return None
        w, h = int(c["width"]), int(c["height"])
        bg = _html.escape(str(c["background"]), quote=True)
        parts = [
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">',
            f'  <rect width="100%" height="100%" fill="{bg}" />',
        ]
        for el in c.get("elements", []):
            etype = el.get("type", "rect")
            x, y, ew, eh = int(el.get("x", 0)), int(el.get("y", 0)), int(el.get("w", 100)), int(el.get("h", 60))
            fill = _html.escape(str(el.get("fill", "#1e293b")), quote=True)
            stroke = _html.escape(str(el.get("stroke", "#38bdf8")), quote=True)
            color = _html.escape(str(el.get("color", "#f8fafc")), quote=True)
            fs = int(el.get("fontSize", 18))
            rx = int(el.get("rx", 10))
            txt = _html.escape(str(el.get("text", "")))
            if etype == "circle":
                cx, cy = x + ew // 2, y + eh // 2
                r = min(ew, eh) // 2
                parts.append(f'  <circle cx="{cx}" cy="{cy}" r="{r}" fill="{fill}" stroke="{stroke}" stroke-width="2" />')
                if txt:
                    parts.append(f'  <text x="{cx}" y="{cy + fs // 3}" fill="{color}" font-family="sans-serif" font-size="{fs}" text-anchor="middle">{txt}</text>')
            elif etype == "text":
                parts.append(f'  <text x="{x}" y="{y + fs}" fill="{color}" font-family="sans-serif" font-size="{fs}" font-weight="600">{txt}</text>')
            else:
                # rect / card / button
                parts.append(f'  <rect x="{x}" y="{y}" width="{ew}" height="{eh}" rx="{rx}" fill="{fill}" stroke="{stroke}" stroke-width="2" />')
                if txt:
                    tx = x + ew // 2 if etype == "button" else x + 18
                    ty = y + eh // 2 + fs // 3 if etype == "button" else y + 32
                    anchor = "middle" if etype == "button" else "start"
                    parts.append(f'  <text x="{tx}" y="{ty}" fill="{color}" font-family="sans-serif" font-size="{fs}" text-anchor="{anchor}">{txt}</text>')
        parts.append("</svg>")
        return "\n".join(parts)

    def export_canvas(self, canvas_id: str, filename: str = "", fmt: str = "svg") -> Dict[str, Any]:
        c = self.get_canvas(canvas_id)
        if not c:
            raise ValueError(f"Canvas '{canvas_id}' not found.")
        svg = self.render_svg(canvas_id) or ""
        ext = "html" if (fmt or "").strip().lower() == "html" else "svg"
        safe_base = re.sub(r"[^a-zA-Z0-9_-]", "_", (filename or c["name"] or canvas_id).strip()).strip("_") or canvas_id
        if safe_base.endswith(f".{ext}"):
            out_name = safe_base
        else:
            out_name = f"{safe_base}.{ext}"
        dest = (self.designs_dir / out_name).resolve()
        if not dest.is_relative_to(self.designs_dir):
            raise PermissionError("Invalid export path.")
        if ext == "html":
            title = _html.escape(c["name"])
            content = (
                f"<!doctype html><html><head><meta charset='utf-8'><title>{title}</title>"
                f"<style>body{{margin:0;background:#020617;display:grid;place-items:center;min-height:100vh;}}</style>"
                f"</head><body>{svg}</body></html>"
            )
            dest.write_text(content, encoding="utf-8")
        else:
            dest.write_text(svg, encoding="utf-8")
        return {
            "canvas_id": canvas_id,
            "format": ext,
            "output_file": str(dest.relative_to(self.workspace_dir)),
            "bytes": dest.stat().st_size,
        }
