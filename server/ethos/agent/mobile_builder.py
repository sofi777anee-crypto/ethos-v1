"""Mobile App Builder (Phase 15 - v00.15.0): Expo React Native & Installable Mobile PWA scaffolds."""

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import html as _html
import json
import threading
from pathlib import Path
import re
import shutil
from typing import Any, Dict, List, Optional
import uuid
import zipfile


@dataclass
class MobileAppProject:
    app_id: str
    slug: str
    title: str
    framework: str  # "pwa" or "react_native"
    screens: List[str] = field(default_factory=list)
    root_dir: str = ""
    entry_url: str = ""
    created_at: str = ""


class MobileAppBuilder:
    """Scaffolds installable Mobile PWAs and Expo/React Native projects under workspace/mobile_apps/<slug>."""

    def __init__(self, workspace_dir: Path, data_dir: Path, webapp_host: Any = None) -> None:
        self.workspace_dir = workspace_dir.resolve()
        self.data_dir = data_dir.resolve()
        self.webapp_host = webapp_host
        self.apps_root = (self.workspace_dir / "mobile_apps").resolve()
        self.registry_file = (self.data_dir / "mobile_apps.json").resolve()
        self.apps_root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        if not self.registry_file.exists():
            self.registry_file.write_text("[]", encoding="utf-8")

    @staticmethod
    def _sanitize_slug(slug: str) -> str:
        clean = re.sub(r"[^a-z0-9_-]", "-", (slug or "").strip().lower()).strip("-_")
        if not clean or len(clean) > 64:
            raise ValueError("Invalid mobile app slug.")
        return clean

    def _load(self) -> List[MobileAppProject]:
        raw = json.loads(self.registry_file.read_text(encoding="utf-8"))
        return [MobileAppProject(**x) for x in raw]

    def _save(self, items: List[MobileAppProject]) -> None:
        self.registry_file.write_text(
            json.dumps([asdict(x) for x in items], ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    @staticmethod
    def _build_pwa_files(slug: str, title: str, screens: List[str]) -> Dict[str, str]:
        safe_title = _html.escape(title)
        tabs_html = "".join(
            f'<button class="tab{" active" if i == 0 else ""}" onclick="showTab({i})">{_html.escape(s)}</button>'
            for i, s in enumerate(screens)
        )
        panels_html = "".join(
            f'<section class="panel{" active" if i == 0 else ""}" id="p{i}"><h2>{_html.escape(s)}</h2><p>Ready in {safe_title} Mobile App.</p></section>'
            for i, s in enumerate(screens)
        )
        index_html = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover"/>
<meta name="theme-color" content="#0f172a"/>
<link rel="manifest" href="manifest.json"/>
<title>{safe_title}</title>
<style>
  *{{box-sizing:border-box;font-family:system-ui,-apple-system,sans-serif}}
  body{{margin:0;background:#020617;color:#f8fafc;display:flex;flex-direction:column;height:100vh}}
  header{{padding:16px 18px;background:#0f172a;border-bottom:1px solid #1e293b;font-weight:700;font-size:17px}}
  main{{flex:1;padding:18px;overflow:auto}}
  .panel{{display:none;background:#0f172a;border:1px solid #1e293b;border-radius:16px;padding:18px}}
  .panel.active{{display:block}}
  nav{{display:flex;background:#0f172a;border-top:1px solid #1e293b;padding:8px}}
  .tab{{flex:1;background:none;border:none;color:#94a3b8;padding:10px;font-weight:600;cursor:pointer;border-radius:10px}}
  .tab.active{{color:#38bdf8;background:#1e293b}}
</style>
</head>
<body>
  <header>{safe_title}</header>
  <main>{panels_html}</main>
  <nav>{tabs_html}</nav>
  <script>
    function showTab(i){{
      document.querySelectorAll('.tab').forEach((b,idx)=>b.classList.toggle('active',idx===i));
      document.querySelectorAll('.panel').forEach((p,idx)=>p.classList.toggle('active',idx===i));
    }}
    if('serviceWorker' in navigator){{ navigator.serviceWorker.register('sw.js').catch(()=>{{}}); }}
  </script>
</body>
</html>"""
        manifest = json.dumps({
            "name": title,
            "short_name": title[:12],
            "start_url": f"/apps/{slug}/",
            "display": "standalone",
            "background_color": "#020617",
            "theme_color": "#0f172a",
            "icons": [{"src": "icon.svg", "sizes": "any", "type": "image/svg+xml"}],
        }, ensure_ascii=False, indent=2)
        sw_js = "self.addEventListener('install', () => self.skipWaiting());\nself.addEventListener('fetch', () => {});\n"
        icon_svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128"><rect width="128" height="128" rx="28" fill="#0f172a"/><circle cx="64" cy="64" r="34" fill="#38bdf8"/></svg>'
        return {"index.html": index_html, "manifest.json": manifest, "sw.js": sw_js, "icon.svg": icon_svg}

    @staticmethod
    def _build_rn_files(slug: str, title: str, screens: List[str]) -> Dict[str, str]:
        pkg = json.dumps({
            "name": slug,
            "version": "1.0.0",
            "main": "node_modules/expo/AppEntry.js",
            "scripts": {"start": "expo start", "android": "expo start --android", "ios": "expo start --ios"},
            "dependencies": {"expo": "~51.0.0", "react": "18.2.0", "react-native": "0.74.5"},
        }, indent=2)
        app_json = json.dumps({
            "expo": {"name": title, "slug": slug, "version": "1.0.0", "orientation": "portrait"}
        }, indent=2)
        screens_arr = json.dumps(screens)
        app_tsx = f"""import React, {{ useState }} from 'react';
import {{ SafeAreaView, StyleSheet, Text, TouchableOpacity, View }} from 'react-native';

const SCREENS = {screens_arr};

export default function App() {{
  const [tab, setTab] = useState(0);
  return (
    <SafeAreaView style={{styles.root}}>
      <View style={{styles.header}}><Text style={{styles.title}}>{_html.escape(title).replace('{', '').replace('}', '')}</Text></View>
      <View style={{styles.body}}><Text style={{styles.heading}}>{{SCREENS[tab]}}</Text></View>
      <View style={{styles.nav}}>
        {{SCREENS.map((s, i) => (
          <TouchableOpacity key={{s}} style={{[styles.tab, tab === i && styles.tabActive]}} onPress={{() => setTab(i)}}>
            <Text style={{styles.tabText}}>{{s}}</Text>
          </TouchableOpacity>
        ))}}
      </View>
    </SafeAreaView>
  );
}}

const styles = StyleSheet.create({{
  root: {{ flex: 1, backgroundColor: '#020617' }},
  header: {{ padding: 16, backgroundColor: '#0f172a' }},
  title: {{ color: '#f8fafc', fontSize: 18, fontWeight: '700' }},
  body: {{ flex: 1, padding: 20 }},
  heading: {{ color: '#38bdf8', fontSize: 22, fontWeight: '600' }},
  nav: {{ flexDirection: 'row', backgroundColor: '#0f172a', padding: 8 }},
  tab: {{ flex: 1, padding: 10, alignItems: 'center', borderRadius: 8 }},
  tabActive: {{ backgroundColor: '#1e293b' }},
  tabText: {{ color: '#e2e8f0', fontWeight: '600' }}
}});
"""
        return {"package.json": pkg, "app.json": app_json, "App.tsx": app_tsx}

    def create_app(
        self,
        slug: str,
        title: str = "",
        framework: str = "pwa",
        screens: Optional[List[str]] = None,
        publish_pwa: bool = True,
    ) -> Dict[str, Any]:
        with self._lock:
            clean_slug = self._sanitize_slug(slug)
            fw = (framework or "pwa").strip().lower()
            if fw not in ("pwa", "react_native"):
                fw = "pwa"
            scr = [str(s).strip() for s in (screens or ["Home", "Explore", "Profile"]) if str(s).strip()] or ["Home"]
            app_title = (title or clean_slug).strip()

            app_dir = (self.apps_root / clean_slug).resolve()
            if not app_dir.is_relative_to(self.apps_root):
                raise PermissionError("Invalid mobile app directory.")
            app_dir.mkdir(parents=True, exist_ok=True)

            files = self._build_pwa_files(clean_slug, app_title, scr) if fw == "pwa" else self._build_rn_files(clean_slug, app_title, scr)
            for fname, content in files.items():
                (app_dir / fname).write_text(content, encoding="utf-8")

            entry_url = ""
            if fw == "pwa" and publish_pwa and self.webapp_host is not None:
                hosted = self.webapp_host.publish_app(slug=clean_slug, title=app_title, files=files)
                entry_url = hosted["entry_url"]

            now = datetime.now(timezone.utc).isoformat()
            items = self._load()
            items = [x for x in items if x.slug != clean_slug]
            rec = MobileAppProject(
                app_id=uuid.uuid4().hex[:8],
                slug=clean_slug,
                title=app_title,
                framework=fw,
                screens=scr,
                root_dir=str(app_dir.relative_to(self.workspace_dir)),
                entry_url=entry_url,
                created_at=now,
            )
            items.append(rec)
            self._save(items)
            return asdict(rec)

    def list_apps(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [asdict(x) for x in self._load()]

    def export_zip(self, slug: str) -> Dict[str, Any]:
        with self._lock:
            clean_slug = self._sanitize_slug(slug)
            app_dir = (self.apps_root / clean_slug).resolve()
            if not app_dir.is_dir():
                raise ValueError(f"Mobile app '{clean_slug}' not found.")
            out_zip = (self.apps_root / f"{clean_slug}.zip").resolve()
            with zipfile.ZipFile(out_zip, "w", zipfile.ZIP_DEFLATED) as zf:
                for fp in sorted(app_dir.rglob("*")):
                    if fp.is_file():
                        zf.write(fp, arcname=str(Path(clean_slug) / fp.relative_to(app_dir)))
            return {"slug": clean_slug, "zip_file": str(out_zip.relative_to(self.workspace_dir)), "bytes": out_zip.stat().st_size}

    def delete_app(self, slug: str) -> bool:
        with self._lock:
            clean_slug = self._sanitize_slug(slug)
            items = self._load()
            filtered = [x for x in items if x.slug != clean_slug]
            if len(filtered) == len(items):
                return False
            self._save(filtered)
            app_dir = (self.apps_root / clean_slug).resolve()
            if app_dir.exists() and app_dir.is_relative_to(self.apps_root):
                shutil.rmtree(app_dir, ignore_errors=True)
            return True
