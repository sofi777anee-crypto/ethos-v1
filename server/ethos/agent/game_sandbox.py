"""Game Dev Sandbox Manager (Phase 9 - v00.09.0): HTML5 Canvas playable game scaffolds & leaderboards."""

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import html as _html
import json
import threading
import mimetypes
from pathlib import Path
import re
import shutil
from typing import Any, Dict, List, Optional, Tuple
import uuid


@dataclass
class GameProject:
    game_id: str
    slug: str
    title: str
    genre: str
    entry_url: str
    root_dir: str
    created_at: str = ""
    updated_at: str = ""


def _build_arcade_html(title: str, slug: str, genre: str) -> str:
    safe_title = _html.escape(title)
    safe_slug = _html.escape(slug, quote=True)
    accent = "#38bdf8" if genre == "space_shooter" else ("#a855f7" if genre == "platformer" else "#22c55e")
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>{safe_title} — Ethos Game Sandbox</title>
<style>
  body{{margin:0;background:#020617;color:#f8fafc;font-family:system-ui,sans-serif;display:flex;flex-direction:column;align-items:center;justify-content:center;min-height:100vh;gap:12px}}
  .hud{{display:flex;gap:20px;font-size:15px;font-weight:600;background:#0f172a;padding:10px 18px;border-radius:10px;border:1px solid #1e293b}}
  canvas{{background:#090d16;border:2px solid {accent};border-radius:12px;box-shadow:0 0 30px rgba(56,189,248,.15);max-width:95vw}}
  button{{background:{accent};color:#020617;border:none;border-radius:8px;padding:8px 16px;font-weight:700;cursor:pointer}}
</style>
</head>
<body>
  <div class="hud">
    <span>{safe_title} ({_html.escape(genre)})</span>
    <span>Score: <b id="score">0</b></span>
    <span>Lives: <b id="lives">3</b></span>
    <button onclick="resetGame()">Restart</button>
  </div>
  <canvas id="c" width="640" height="400"></canvas>
<script>
const canvas = document.getElementById('c'), ctx = canvas.getContext('2d');
let px = 300, score = 0, lives = 3, items = [], over = false;
const keys = {{}};
window.addEventListener('keydown', e => keys[e.key] = true);
window.addEventListener('keyup', e => keys[e.key] = false);
function resetGame(){{ px=300; score=0; lives=3; items=[]; over=false; document.getElementById('score').textContent=0; document.getElementById('lives').textContent=3; }}
async function submitScore(){{
  try{{ await fetch('/api/games/{safe_slug}/scores',{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify({{player:'Player',score}})}}); }}catch(e){{}}
}}
function loop(){{
  ctx.clearRect(0,0,canvas.width,canvas.height);
  if(!over){{
    if(keys['ArrowLeft']||keys['a']) px = Math.max(10, px-6);
    if(keys['ArrowRight']||keys['d']) px = Math.min(canvas.width-50, px+6);
    if(Math.random()<0.05) items.push({{x:Math.random()*(canvas.width-20),y:0,vy:2+Math.random()*3,good:Math.random()>0.35}});
    for(let i=items.length-1;i>=0;i--){{
      const it=items[i]; it.y+=it.vy;
      ctx.fillStyle = it.good ? '#22c55e' : '#ef4444';
      ctx.beginPath(); ctx.arc(it.x,it.y,10,0,Math.PI*2); ctx.fill();
      if(it.y>350 && it.y<385 && it.x>px-10 && it.x<px+50){{
        if(it.good){{ score+=10; document.getElementById('score').textContent=score; }}
        else {{ lives--; document.getElementById('lives').textContent=lives; if(lives<=0){{ over=true; submitScore(); }} }}
        items.splice(i,1);
      }} else if(it.y>canvas.height){{ items.splice(i,1); }}
    }}
    ctx.fillStyle='{accent}'; ctx.fillRect(px,360,44,14);
  }} else {{
    ctx.fillStyle='#f8fafc'; ctx.font='bold 24px sans-serif'; ctx.textAlign='center';
    ctx.fillText('Game Over! Score: '+score, canvas.width/2, canvas.height/2);
  }}
  requestAnimationFrame(loop);
}}
requestAnimationFrame(loop);
</script>
</body>
</html>"""


class GameSandboxManager:
    """Manages playable HTML5 Canvas games under workspace/games/<slug> and persistent leaderboards."""

    def __init__(self, workspace_dir: Path, data_dir: Path, route_prefix: str = "/games/") -> None:
        self.workspace_dir = workspace_dir.resolve()
        self.data_dir = data_dir.resolve()
        self.route_prefix = route_prefix if route_prefix.endswith("/") else route_prefix + "/"
        self.games_root = (self.workspace_dir / "games").resolve()
        self.registry_file = (self.data_dir / "games.json").resolve()
        self.scores_file = (self.data_dir / "game_scores.json").resolve()
        self.games_root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        if not self.registry_file.exists():
            self.registry_file.write_text("[]", encoding="utf-8")
        if not self.scores_file.exists():
            self.scores_file.write_text("{}", encoding="utf-8")

    @staticmethod
    def _sanitize_slug(slug: str) -> str:
        clean = re.sub(r"[^a-z0-9_-]", "-", (slug or "").strip().lower()).strip("-_")
        if not clean or len(clean) > 64:
            raise ValueError("Invalid game slug.")
        return clean

    def _load(self) -> List[GameProject]:
        raw = json.loads(self.registry_file.read_text(encoding="utf-8"))
        return [GameProject(**item) for item in raw]

    def _save(self, items: List[GameProject]) -> None:
        self.registry_file.write_text(
            json.dumps([asdict(x) for x in items], ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def create_game(
        self,
        slug: str,
        title: str = "",
        genre: str = "arcade_dodger",
        custom_html: str = "",
    ) -> Dict[str, Any]:
        with self._lock:
            clean_slug = self._sanitize_slug(slug)
            gdir = (self.games_root / clean_slug).resolve()
            if not gdir.is_relative_to(self.games_root):
                raise PermissionError("Invalid game directory.")
            gdir.mkdir(parents=True, exist_ok=True)

            gtitle = (title or clean_slug).strip()
            ggenre = (genre or "arcade_dodger").strip().lower()
            html_code = custom_html.strip() if (custom_html and custom_html.strip()) else _build_arcade_html(gtitle, clean_slug, ggenre)
            (gdir / "index.html").write_text(html_code, encoding="utf-8")

            now = datetime.now(timezone.utc).isoformat()
            items = self._load()
            existing = next((g for g in items if g.slug == clean_slug), None)
            if existing:
                existing.title = gtitle
                existing.genre = ggenre
                existing.updated_at = now
                rec = existing
            else:
                rec = GameProject(
                    game_id=uuid.uuid4().hex[:8],
                    slug=clean_slug,
                    title=gtitle,
                    genre=ggenre,
                    entry_url=f"{self.route_prefix}{clean_slug}/",
                    root_dir=str(gdir.relative_to(self.workspace_dir)),
                    created_at=now,
                    updated_at=now,
                )
                items.append(rec)
            self._save(items)
            return asdict(rec)

    def update_game_files(self, slug: str, files: Dict[str, str]) -> Dict[str, Any]:
        with self._lock:
            clean_slug = self._sanitize_slug(slug)
            gdir = (self.games_root / clean_slug).resolve()
            if not gdir.exists():
                raise ValueError(f"Game '{clean_slug}' not found.")
            written: List[str] = []
            for rel_path, content in (files or {}).items():
                dest = (gdir / rel_path.lstrip("/")).resolve()
                if not dest.is_relative_to(gdir):
                    raise PermissionError(f"Path traversal in game file: {rel_path}")
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(content, encoding="utf-8")
                written.append(str(dest.relative_to(gdir)))
            items = self._load()
            for g in items:
                if g.slug == clean_slug:
                    g.updated_at = datetime.now(timezone.utc).isoformat()
            self._save(items)
            return {"slug": clean_slug, "updated_files": written}

    def list_games(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [asdict(g) for g in self._load()]

    def get_game(self, slug: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            clean_slug = self._sanitize_slug(slug)
            for g in self._load():
                if g.slug == clean_slug:
                    return asdict(g)
            return None

    def delete_game(self, slug: str) -> bool:
        with self._lock:
            clean_slug = self._sanitize_slug(slug)
            items = self._load()
            filtered = [g for g in items if g.slug != clean_slug]
            if len(filtered) == len(items):
                return False
            self._save(filtered)
            gdir = (self.games_root / clean_slug).resolve()
            if gdir.exists() and gdir.is_relative_to(self.games_root):
                shutil.rmtree(gdir, ignore_errors=True)
            return True

    def resolve_game_file(self, slug: str, rel_path: str = "") -> Optional[Tuple[Path, str]]:
        g = self.get_game(slug)
        if not g:
            return None
        gdir = (self.games_root / g["slug"]).resolve()
        clean_rel = (rel_path or "").lstrip("/") or "index.html"
        if clean_rel.endswith("/"):
            clean_rel += "index.html"
        target = (gdir / clean_rel).resolve()
        if not target.is_relative_to(gdir) or not target.is_file():
            return None
        mime, _ = mimetypes.guess_type(str(target))
        return target, (mime or "application/octet-stream")

    def submit_score(self, slug: str, player: str, score: int) -> List[Dict[str, Any]]:
        with self._lock:
            clean_slug = self._sanitize_slug(slug)
            if not self.get_game(clean_slug):
                raise ValueError(f"Game '{clean_slug}' not found.")
            all_scores = json.loads(self.scores_file.read_text(encoding="utf-8"))
            board = all_scores.setdefault(clean_slug, [])
            board.append({
                "player": (player or "Player").strip()[:40],
                "score": int(score),
                "recorded_at": datetime.now(timezone.utc).isoformat(),
            })
            board.sort(key=lambda r: -int(r.get("score", 0)))
            all_scores[clean_slug] = board[:50]
            self.scores_file.write_text(json.dumps(all_scores, ensure_ascii=False, indent=2), encoding="utf-8")
            return all_scores[clean_slug][:10]

    def get_leaderboard(self, slug: str, limit: int = 10) -> List[Dict[str, Any]]:
        with self._lock:
            clean_slug = self._sanitize_slug(slug)
            all_scores = json.loads(self.scores_file.read_text(encoding="utf-8"))
            return list(all_scores.get(clean_slug, []))[: max(1, min(int(limit or 10), 50))]
