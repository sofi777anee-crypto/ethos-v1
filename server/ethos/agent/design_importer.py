"""Design / Figma-to-Code Importer (Phase 10 - v00.10.0)."""

import html as _html
import json
from pathlib import Path
import re
from typing import Any, Dict, List, Optional


class DesignToCodeImporter:
    """Converts Figma JSON trees, Design Canvas boards, or SVG mockups into clean HTML/CSS."""

    def __init__(self, workspace_dir: Path, webapp_host: Any = None, design_canvas: Any = None) -> None:
        self.workspace_dir = workspace_dir.resolve()
        self.webapp_host = webapp_host
        self.design_canvas = design_canvas
        self.output_root = (self.workspace_dir / "imported_designs").resolve()
        self.output_root.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _rgba_to_css(fills: Any, default: str = "transparent") -> str:
        if not isinstance(fills, list) or not fills:
            return default
        for f in fills:
            if not isinstance(f, dict) or f.get("visible", True) is False:
                continue
            col = f.get("color")
            if isinstance(col, dict):
                r = int(round(float(col.get("r", 0)) * 255))
                g = int(round(float(col.get("g", 0)) * 255))
                b = int(round(float(col.get("b", 0)) * 255))
                a = round(float(col.get("a", f.get("opacity", 1.0))), 3)
                return f"rgba({r}, {g}, {b}, {a})"
        return default

    def _render_figma_node(self, node: Dict[str, Any], origin_x: float = 0.0, origin_y: float = 0.0, counter: Optional[List[int]] = None, depth: int = 0, max_depth: int = 32) -> str:
        if depth > max_depth:
            return ""
        if counter is None:
            counter = [0]
        counter[0] += 1
        ntype = str(node.get("type") or "FRAME").upper()
        name = _html.escape(str(node.get("name") or ntype), quote=True)
        box = node.get("absoluteBoundingBox") or {}
        x = float(box.get("x", 0.0)) - origin_x
        y = float(box.get("y", 0.0)) - origin_y
        w = float(box.get("width", 240.0))
        h = float(box.get("height", 80.0))
        radius = float(node.get("cornerRadius", 0.0))
        bg = self._rgba_to_css(node.get("fills"), default="transparent")

        children_html = ""
        children = node.get("children") or []
        if isinstance(children, list) and children:
            child_ox = float(box.get("x", origin_x))
            child_oy = float(box.get("y", origin_y))
            children_html = "\n".join(
                self._render_figma_node(ch, origin_x=child_ox, origin_y=child_oy, counter=counter, depth=depth + 1, max_depth=max_depth)
                for ch in children
                if isinstance(ch, dict)
            )

        if ntype == "TEXT":
            txt = _html.escape(str(node.get("characters") or node.get("name") or ""))
            st = node.get("style") or {}
            fs = int(st.get("fontSize", 16))
            fw = int(st.get("fontWeight", 500))
            col = self._rgba_to_css(node.get("fills"), default="#f8fafc")
            return (
                f'<div data-figma="{name}" style="position:absolute;left:{x:.1f}px;top:{y:.1f}px;'
                f'width:{w:.1f}px;min-height:{h:.1f}px;color:{col};font-size:{fs}px;font-weight:{fw};">'
                f"{txt}</div>"
            )

        is_btn = "button" in name.lower() or "btn" in name.lower()
        tag = "button" if is_btn else "div"
        extra_css = "cursor:pointer;border:none;" if is_btn else ""
        return (
            f'<{tag} data-figma="{name}" style="position:absolute;left:{x:.1f}px;top:{y:.1f}px;'
            f'width:{w:.1f}px;height:{h:.1f}px;background:{bg};border-radius:{radius:.1f}px;{extra_css}">'
            f"{children_html}</{tag}>"
        )

    def figma_json_to_html(self, figma_data: Dict[str, Any], title: str = "") -> Dict[str, Any]:
        root = figma_data.get("document") or figma_data
        # Unwrap DOCUMENT -> CANVAS -> first FRAME if present
        if str(root.get("type", "")).upper() == "DOCUMENT" and root.get("children"):
            root = root["children"][0]
        if str(root.get("type", "")).upper() == "CANVAS" and root.get("children"):
            root = root["children"][0]

        box = root.get("absoluteBoundingBox") or {}
        ox = float(box.get("x", 0.0))
        oy = float(box.get("y", 0.0))
        w = int(float(box.get("width", 1024)))
        h = int(float(box.get("height", 720)))
        bg = self._rgba_to_css(root.get("fills"), default="#0f172a")
        counter = [0]
        inner = "\n".join(
            self._render_figma_node(ch, origin_x=ox, origin_y=oy, counter=counter)
            for ch in (root.get("children") or [])
            if isinstance(ch, dict)
        )
        page_title = _html.escape(title or str(root.get("name") or "Imported Figma Design"))
        html_doc = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>{page_title}</title>
<style>
  *{{box-sizing:border-box;font-family:system-ui,-apple-system,sans-serif}}
  body{{margin:0;background:#020617;display:flex;justify-content:center;padding:24px}}
  .figma-frame{{position:relative;width:{w}px;min-height:{h}px;background:{bg};overflow:hidden;border-radius:16px;box-shadow:0 24px 60px rgba(0,0,0,.45)}}
</style>
</head>
<body>
  <main class="figma-frame">
{inner}
  </main>
</body>
</html>"""
        return {"source_type": "figma", "node_count": counter[0], "title": page_title, "html": html_doc}

    def canvas_to_html(self, canvas: Dict[str, Any]) -> Dict[str, Any]:
        w = int(canvas.get("width", 1200))
        h = int(canvas.get("height", 800))
        bg = _html.escape(str(canvas.get("background", "#0f172a")), quote=True)
        title = _html.escape(str(canvas.get("name", "Canvas Export")))
        parts: List[str] = []
        for el in canvas.get("elements", []):
            etype = el.get("type", "rect")
            x, y, ew, eh = int(el.get("x", 0)), int(el.get("y", 0)), int(el.get("w", 120)), int(el.get("h", 60))
            fill = _html.escape(str(el.get("fill", "#1e293b")), quote=True)
            stroke = _html.escape(str(el.get("stroke", "#38bdf8")), quote=True)
            color = _html.escape(str(el.get("color", "#f8fafc")), quote=True)
            fs = int(el.get("fontSize", 18))
            rx = int(el.get("rx", 10))
            txt = _html.escape(str(el.get("text", "")))
            if etype == "button":
                parts.append(
                    f'<button style="position:absolute;left:{x}px;top:{y}px;width:{ew}px;height:{eh}px;'
                    f'background:{fill};border:2px solid {stroke};border-radius:{rx}px;color:{color};font-size:{fs}px;font-weight:600;cursor:pointer">{txt}</button>'
                )
            elif etype == "text":
                parts.append(
                    f'<div style="position:absolute;left:{x}px;top:{y}px;color:{color};font-size:{fs}px;font-weight:600">{txt}</div>'
                )
            else:
                rad = "50%" if etype == "circle" else f"{rx}px"
                parts.append(
                    f'<div style="position:absolute;left:{x}px;top:{y}px;width:{ew}px;height:{eh}px;'
                    f'background:{fill};border:2px solid {stroke};border-radius:{rad};color:{color};font-size:{fs}px;padding:14px">{txt}</div>'
                )
        html_doc = f"""<!doctype html>
<html lang="en">
<head><meta charset="utf-8"/><title>{title}</title>
<style>*{{box-sizing:border-box;font-family:system-ui,sans-serif}}body{{margin:0;background:#020617;display:grid;place-items:center;min-height:100vh}}</style>
</head>
<body><main style="position:relative;width:{w}px;height:{h}px;background:{bg};border-radius:14px;overflow:hidden">{''.join(parts)}</main></body>
</html>"""
        return {"source_type": "design_canvas", "node_count": len(parts), "title": title, "html": html_doc}

    def import_to_workspace(
        self,
        source: str,
        output_slug: str,
        title: str = "",
        publish_webapp: bool = False,
    ) -> Dict[str, Any]:
        clean_slug = re.sub(r"[^a-z0-9_-]", "-", (output_slug or "imported-ui").strip().lower()).strip("-_") or "imported-ui"
        raw = (source or "").strip()
        converted: Dict[str, Any]

        # 1. Check if source is a Design Canvas ID
        if self.design_canvas is not None and not raw.startswith("{") and not raw.startswith("<"):
            c = self.design_canvas.get_canvas(raw)
            if c:
                converted = self.canvas_to_html(c)
            else:
                raise ValueError(f"Design source '{raw}' is neither valid JSON/SVG nor an existing canvas_id.")
        elif raw.startswith("<"):
            page_title = _html.escape(title or clean_slug)
            converted = {
                "source_type": "svg",
                "node_count": raw.count("<"),
                "title": page_title,
                "html": f"<!doctype html><html><head><meta charset='utf-8'><title>{page_title}</title></head><body style='margin:0;background:#020617;display:grid;place-items:center;min-height:100vh'>{raw}</body></html>",
            }
        else:
            parsed = json.loads(raw)
            if "elements" in parsed and "canvas_id" in parsed:
                converted = self.canvas_to_html(parsed)
            else:
                converted = self.figma_json_to_html(parsed, title=title)

        dest_dir = (self.output_root / clean_slug).resolve()
        if not dest_dir.is_relative_to(self.output_root):
            raise PermissionError("Invalid output slug.")
        dest_dir.mkdir(parents=True, exist_ok=True)
        index_path = dest_dir / "index.html"
        index_path.write_text(converted["html"], encoding="utf-8")

        out: Dict[str, Any] = {
            "slug": clean_slug,
            "source_type": converted["source_type"],
            "node_count": converted["node_count"],
            "output_file": str(index_path.relative_to(self.workspace_dir)),
        }
        if publish_webapp and self.webapp_host is not None:
            app_rec = self.webapp_host.publish_app(
                slug=clean_slug,
                title=title or converted["title"],
                files={"index.html": converted["html"]},
            )
            out["entry_url"] = app_rec["entry_url"]
        return out
