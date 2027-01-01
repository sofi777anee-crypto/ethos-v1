ADMIN_PORTAL_HTML = """<!doctype html>
<html lang="en">
<head><meta charset="utf-8"/><title>Ethos Admin, Quotas & Billing Portal</title>
<style>
  body{margin:0;font-family:system-ui,sans-serif;background:#020617;color:#e2e8f0;padding:24px}
  .grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:14px;margin:16px 0}
  .card{background:#0f172a;border:1px solid #1e293b;border-radius:12px;padding:16px}
  .row{display:flex;justify-content:space-between;gap:12px;align-items:center;flex-wrap:wrap;padding:10px 0;border-bottom:1px solid #1e293b}
  .controls{display:flex;gap:8px;align-items:center}
  .muted{color:#94a3b8;font-size:12px}
  button,select{background:#2563eb;color:#fff;border:none;border-radius:8px;padding:8px 14px;font-weight:600;cursor:pointer}
  select{background:#1e293b;border:1px solid #334155}
</style>
</head>
<body>
  <h2>Ethos Admin, Quotas &amp; Billing Portal</h2>
  <div class="grid" id="metrics"></div>
  <div class="card">
    <h3>Registered accounts</h3>
    <div id="accounts"></div>
    <h3 style="margin-top:18px;">Local portal (default)</h3>
    <div class="controls" style="margin-bottom:12px;">
      <select id="localPlan"></select>
      <button type="button" onclick="setLocalPlan()">Apply local plan</button>
    </div>
    <pre id="out" style="font-size:12px;color:#94a3b8;margin-top:12px"></pre>
  </div>
  <script>
    function adminToken(){
      let token = sessionStorage.getItem('ethos_admin_token') || '';
      if(!token){ token = prompt('Admin token:') || ''; if(token) sessionStorage.setItem('ethos_admin_token', token); }
      return token;
    }
    async function adminApi(path, opts){
      opts = opts || {};
      const headers = Object.assign({'X-Admin-Token':adminToken()}, opts.headers || {});
      if(opts.body) headers['Content-Type'] = 'application/json';
      const resp = await fetch(path, Object.assign({credentials:'same-origin', headers}, opts));
      let data = {};
      try { data = await resp.json(); } catch(_) {}
      if(!resp.ok || !data.ok) throw new Error(data.error || ('HTTP ' + resp.status));
      return data;
    }
    function renderPlanOptions(select, plans, selected){
      select.textContent = '';
      Object.keys(plans || {}).forEach(p => {
        const o = document.createElement('option');
        o.value = p; o.textContent = p; o.selected = (p === selected);
        select.appendChild(o);
      });
    }
    async function load(){
      let r;
      try { r = await adminApi('/api/admin/overview'); }
      catch(e){ document.getElementById('out').textContent = e.message || 'Admin access required.'; return; }
      const ov = r.overview || {};
      const res = ov.resources || {};
      const box = document.getElementById('metrics');
      box.textContent = '';
      Object.entries(res).forEach(([k,v])=>{
        const c = document.createElement('div'); c.className = 'card';
        const t = document.createElement('div'); t.className = 'muted'; t.textContent = k;
        const n = document.createElement('div'); n.style.cssText = 'font-size:24px;font-weight:700'; n.textContent = String(v);
        c.appendChild(t); c.appendChild(n); box.appendChild(c);
      });
      const plans = ov.plans || {};
      const accounts = ov.registered_accounts || [];
      const accountsBox = document.getElementById('accounts');
      accountsBox.textContent = '';
      if(!accounts.length){
        const empty = document.createElement('div'); empty.className = 'muted'; empty.textContent = 'No registered accounts yet.';
        accountsBox.appendChild(empty);
      }
      accounts.forEach(a => {
        const row = document.createElement('div'); row.className = 'row';
        const info = document.createElement('div');
        const title = document.createElement('strong'); title.textContent = a.email || a.user_id;
        const sub = document.createElement('div'); sub.className = 'muted';
        sub.textContent = a.user_id + ' · ' + (a.tokens_used || 0) + ' / ' + (a.token_quota || 0) + ' tokens';
        info.appendChild(title); info.appendChild(sub);
        const controls = document.createElement('div'); controls.className = 'controls';
        const sel = document.createElement('select'); sel.id = 'plan-' + a.user_id;
        renderPlanOptions(sel, plans, a.plan || 'free');
        const btn = document.createElement('button'); btn.type = 'button'; btn.textContent = 'Apply';
        btn.onclick = () => setAccountPlan(a.user_id);
        controls.appendChild(sel); controls.appendChild(btn); row.appendChild(info); row.appendChild(controls);
        accountsBox.appendChild(row);
      });
      renderPlanOptions(document.getElementById('localPlan'), plans, (r.default_billing || {}).plan || 'free');
      document.getElementById('out').textContent = JSON.stringify({registered_accounts: accounts.length, local_plan: (r.default_billing || {}).plan || 'free'}, null, 2);
    }
    async function setAccountPlan(uid){
      const sel = document.getElementById('plan-' + uid);
      const plan = sel ? sel.value : 'free';
      try {
        await adminApi('/api/admin/billing', {method:'POST', body: JSON.stringify({action:'set_plan', account_id: uid, plan})});
        await load();
      } catch(e){ document.getElementById('out').textContent = e.message; }
    }
    async function setLocalPlan(){
      const plan = document.getElementById('localPlan').value;
      try {
        await adminApi('/api/admin/billing', {method:'POST', body: JSON.stringify({action:'set_plan', account_id:'default', plan})});
        await load();
      } catch(e){ document.getElementById('out').textContent = e.message; }
    }
    load();
  </script>
</body>
</html>"""

DESIGN_STUDIO_HTML = '<!doctype html>\n<html lang="en">\n<head>\n<meta charset="utf-8"/>\n<title>Ethos Design Canvas Studio</title>\n<style>\n  body{margin:0;font-family:system-ui,-apple-system,sans-serif;background:#020617;color:#e2e8f0;display:flex;height:100vh}\n  aside{width:270px;background:#0f172a;border-right:1px solid #1e293b;padding:16px;display:flex;flex-direction:column;gap:10px}\n  main{flex:1;display:flex;flex-direction:column;align-items:center;justify-content:center;padding:20px;overflow:auto}\n  button,input,select{background:#1e293b;color:#f8fafc;border:1px solid #334155;border-radius:8px;padding:8px 10px;font-size:13px}\n  button{cursor:pointer;background:#2563eb;border-color:#3b82f6;font-weight:600}\n  button.sec{background:#1e293b;border-color:#334155}\n  #stage{border:1px solid #334155;border-radius:12px;overflow:hidden;box-shadow:0 20px 50px rgba(0,0,0,.5)}\n</style>\n</head>\n<body>\n<aside>\n  <h2 style="margin:0 0 6px;font-size:16px">Design Canvas Studio</h2>\n  <select id="selCanvas" onchange="loadCanvas(this.value)"></select>\n  <button onclick="newCanvas()">+ New Board</button>\n  <hr style="border-color:#1e293b;width:100%">\n  <input id="elText" placeholder="Element text" value="Ethos Card"/>\n  <button class="sec" onclick="addEl(\'card\')">+ Add Card</button>\n  <button class="sec" onclick="addEl(\'button\')">+ Add Button</button>\n  <button class="sec" onclick="addEl(\'circle\')">+ Add Circle</button>\n  <button class="sec" onclick="addEl(\'text\')">+ Add Text</button>\n  <button onclick="exportSvg()">Export SVG</button>\n  <div id="status" style="font-size:12px;color:#94a3b8"></div>\n</aside>\n<main><div id="stage"></div></main>\n<script>\nlet currentId = \'\';\nasync function refreshList(){\n  const resp = await fetch(\'/api/canvas\',{credentials:\'same-origin\'}); if(resp.status===401){ const em=prompt(\'Login email:\'); const pw=prompt(\'Password:\'); if(em&&pw){ await fetch(\'/api/auth/login\',{method:\'POST\',headers:{\'Content-Type\':\'application/json\'},credentials:\'same-origin\',body:JSON.stringify({email:em,password:pw})}); return refreshList(); } return; } const r = await resp.json();\n  const sel = document.getElementById(\'selCanvas\');\n  sel.innerHTML = \'\';\n  (r.canvases||[]).forEach(c=>{\n    const o = document.createElement(\'option\');\n    o.value = c.canvas_id; o.textContent = c.name + \' (\'+c.canvas_id+\')\';\n    sel.appendChild(o);\n  });\n  if(!currentId && r.canvases && r.canvases.length){ currentId = r.canvases[0].canvas_id; }\n  if(currentId){ sel.value = currentId; loadCanvas(currentId); }\n}\nasync function loadCanvas(id){\n  currentId = id;\n  const r = await fetch(\'/api/canvas/\'+id).then(x=>x.json());\n  document.getElementById(\'stage\').innerHTML = r.svg || \'\';\n}\nasync function newCanvas(){\n  const name = prompt(\'Board name:\', \'Hero Banner\') || \'Hero Banner\';\n  const r = await fetch(\'/api/canvas\',{method:\'POST\',headers:{\'Content-Type\':\'application/json\'},body:JSON.stringify({action:\'create\',name})}).then(x=>x.json());\n  currentId = r.canvas.canvas_id;\n  await refreshList();\n}\nasync function addEl(type){\n  if(!currentId) await newCanvas();\n  const text = document.getElementById(\'elText\').value || type;\n  const x = 60 + Math.floor(Math.random()*500), y = 60 + Math.floor(Math.random()*350);\n  await fetch(\'/api/canvas\',{method:\'POST\',headers:{\'Content-Type\':\'application/json\'},body:JSON.stringify({action:\'add_element\',canvas_id:currentId,element:{type,x,y,w:240,h:type===\'button\'?48:110,text}})}).then(x=>x.json());\n  await loadCanvas(currentId);\n}\nasync function exportSvg(){\n  if(!currentId) return;\n  const r = await fetch(\'/api/canvas\',{method:\'POST\',headers:{\'Content-Type\':\'application/json\'},body:JSON.stringify({action:\'export\',canvas_id:currentId,fmt:\'svg\'})}).then(x=>x.json());\n  document.getElementById(\'status\').textContent = \'Exported: \' + (r.export?.output_file || \'\');\n}\nrefreshList();\n</script>\n</body>\n</html>'

"""Lightweight HTTP Web UI & OpenAI-compatible API server with multi-tenant auth & rate limiting."""

from dataclasses import replace
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from .cloud_sandbox import CloudSandboxManager
from .cancellation import TurnCancelled, cancellable_lock
from .storage_db import CentralStorageDB
from .slash_commands import SLASH_COMMANDS
from .templates_hub import TaskTemplatesManager
import gzip
import hmac
import ipaddress
import json
from .policy import redact_secrets
from .backends import SystemDeviceManager
from .gateway import MessagingWebhookBridge
from .integrations import EmailGateway
from .db import managed_connection
import re
import shutil
import mimetypes
import os
from pathlib import Path
import select
import socket
import threading
import time
import uuid
import urllib.parse
import urllib.request
from typing import Any, Dict, Iterable, Optional

from .accounts import PLAN_QUOTAS
from .voice_dictionary import apply_voice_dictionary
from .core import GeneralAIAgent
from .cron import CronWorker
from .delivery_gate import verify_hosted_site
from .long_term_memory import auto_summarize_session
from .tenant import SlidingWindowRateLimiter, TenantManager


ETHOS_VERSION = "0.5.8"




_CONFIRMATION_REDACTED_KEYS = (
    "password", "passwd", "passphrase", "secret", "token", "api_key", "api-key",
    "apikey", "authorization", "auth", "cookie", "credential", "private_key",
    "privatekey", "access_key", "access-key", "session", "signature", "bearer",
    "key",
)
_CONFIRMATION_SENSITIVE_CONTAINER_KEYS = frozenset({
    "header", "headers", "http_headers", "request_headers", "response_headers",
    "cookies", "credentials",
})
_CONFIRMATION_SECRET_VALUE_RE = re.compile(
    r"(?i)\b(?:basic|bearer)\s+[A-Za-z0-9._~+/=-]{4,}"
)


def _redact_confirmation_text(value: Any, max_value: int = 200) -> str:
    text = "" if value is None else str(value)
    text = _CONFIRMATION_SECRET_VALUE_RE.sub("[REDACTED]", text)
    text = redact_secrets(text)
    if len(text) > max_value:
        text = text[:max_value] + "…"
    return text


def _sanitize_confirmation_reason(reason: Any, max_value: int = 300) -> str:
    return _redact_confirmation_text(reason, max_value=max_value)


def _summarize_confirmation_value(
    value: Any,
    *,
    depth: int,
    max_items: int,
    max_value: int,
    max_depth: int,
    state: Dict[str, int],
    mask_all: bool = False,
) -> Any:
    if mask_all:
        return "[REDACTED]"
    if depth >= max_depth:
        return "[TRUNCATED]"
    state["nodes"] = state.get("nodes", 0) + 1
    if state["nodes"] > 128:
        return "[TRUNCATED]"
    if isinstance(value, dict):
        summary: Dict[str, Any] = {}
        for index, (raw_key, item) in enumerate(value.items()):
            if index >= max_items:
                summary["__truncated__"] = True
                break
            key = str(raw_key)[:80]
            lowered = key.lower()
            if any(marker in lowered for marker in _CONFIRMATION_REDACTED_KEYS):
                summary[key] = "[REDACTED]"
                continue
            summary[key] = _summarize_confirmation_value(
                item,
                depth=depth + 1,
                max_items=max_items,
                max_value=max_value,
                max_depth=max_depth,
                state=state,
                mask_all=(
                    lowered in _CONFIRMATION_SENSITIVE_CONTAINER_KEYS
                    or lowered.endswith("_headers")
                ),
            )
        return summary
    if isinstance(value, (list, tuple)):
        items: list[Any] = []
        for index, item in enumerate(value):
            if index >= max_items:
                items.append("__truncated__")
                break
            items.append(_summarize_confirmation_value(
                item,
                depth=depth + 1,
                max_items=max_items,
                max_value=max_value,
                max_depth=max_depth,
                state=state,
            ))
        return items
    return _redact_confirmation_text(value, max_value=max_value)


def _summarize_confirmation_arguments(arguments: Any, max_items: int = 12, max_value: int = 200) -> Dict[str, Any]:
    """Returns a bounded, recursively redacted argument summary safe for SSE clients."""
    if not isinstance(arguments, dict):
        return {}
    summary = _summarize_confirmation_value(
        arguments,
        depth=0,
        max_items=max_items,
        max_value=max_value,
        max_depth=4,
        state={"nodes": 0},
    )
    return summary if isinstance(summary, dict) else {}


def _safe_err(exc: Exception) -> str:
    txt = redact_secrets(str(exc))
    txt = re.sub(r"([?&]key=)[^&\s]+", r"\1[REDACTED]", txt)
    return txt[:400]


def _user_facing_llm_error(exc: Exception) -> str:
    status = getattr(exc, "status_code", None)
    if status is None:
        status = getattr(exc, "code", None)
    message = _safe_err(exc)
    lowered = message.lower()
    if any(tok in lowered for tok in ("daily_limit", "daily limit", "allowance is used up", "quota exceeded", "insufficient_quota")):
        return "نفدت الحصة اليومية للنموذج الاحتياطي (Astra). جرّب مرة أخرى بعد قليل أو استخدم النموذج الأساسي."
    if status in (502, 503, 504) or any(tok in lowered for tok in ("503", "502", "504", "service temporarily unavailable", "service unavailable", "temporarily unavailable", "bad gateway", "gateway timeout")):
        return "خدمة النموذج غير متاحة مؤقتًا (503). لم يُفقد ما تم تنفيذه؛ أعد إرسال رسالتك بعد قليل للمتابعة."
    if status == 429 or "429" in lowered or "rate limit" in lowered:
        return "تم تجاوز حد الطلبات مؤقتًا. انتظر قليلًا ثم أعد المحاولة."
    if status in (401, 403) or "401" in lowered or "403" in lowered:
        return "رفض مزوّد النموذج الطلب (401/403). تحقّق من صلاحية المفتاح أو الحصة المتاحة."
    if isinstance(exc, TimeoutError) or "timed out" in lowered or "timeout" in lowered:
        return "انتهت مهلة انتظار رد النموذج. حاول مرة أخرى."
    return message or "تعذّر إكمال الطلب."


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Prevent model-discovery requests from bypassing destination validation."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _model_discovery_url_error(raw_url: str, provider: str) -> str:
    """Return a validation error for unsafe model-discovery destinations."""
    try:
        parsed = urllib.parse.urlparse(raw_url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            return "Invalid model API URL."
        if parsed.username or parsed.password:
            return "Credentials embedded in base_url are not allowed."
        host = parsed.hostname.strip("[]").lower().rstrip(".")
        if host in {"169.254.169.254", "metadata.google.internal", "metadata", "metadata.azure.internal"}:
            return "Blocked unsafe metadata endpoint."
        try:
            port = parsed.port or (443 if parsed.scheme == "https" else 80)
        except ValueError:
            return "Invalid port in base_url."
        try:
            addr_infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except OSError:
            return "Could not resolve model API host."
        addresses = {ipaddress.ip_address(info[4][0].split("%", 1)[0]) for info in addr_infos}
        if not addresses:
            return "Could not resolve model API host."
        allow_local_ollama = provider == "ollama" and all(ip.is_loopback for ip in addresses)
        allow_private_opt_in = os.getenv("AGENT_ALLOW_PRIVATE_MODEL_URLS", "").lower() in ("1", "true", "yes")
        if any(not ip.is_global for ip in addresses) and not (allow_local_ollama or allow_private_opt_in):
            return "Private, loopback, link-local, and reserved model API destinations are blocked."
        if any(ip.is_link_local and ip == ipaddress.ip_address("169.254.169.254") for ip in addresses):
            return "Blocked unsafe metadata endpoint."
        return ""
    except Exception:
        return "Invalid model API URL."


_LEGACY_PROFILE_NAME = "Soufyane"
_LEGACY_PROFILE_EMAIL = "soufyane@ethos.bot"
_LEGACY_PROFILE_USER_ID = "310519664117957496"


def _default_connectors() -> list:
    return [
        {"id": "google_workspace", "name": "Google Workspace", "badge": "", "connected": False, "enabled": False},
        {"id": "github", "name": "GitHub / Git", "badge": "", "connected": True, "enabled": True},
        {"id": "telegram", "name": "Telegram Bot", "badge": "", "connected": False, "enabled": False},
        {"id": "docker_sandbox", "name": "Docker Sandbox", "badge": "", "connected": True, "enabled": True},
        {"id": "browser_vision", "name": "Vision Browser", "badge": "Beta", "connected": True, "enabled": True},
        {"id": "mcp_servers", "name": "MCP Servers", "badge": "Beta", "connected": False, "enabled": False},
    ]


def _load_connectors(data_dir: Path) -> list:
    cfile = data_dir / "connectors.json"
    if cfile.is_file():
        try:
            items = json.loads(cfile.read_text(encoding="utf-8"))
            if isinstance(items, list):
                return items
        except Exception:
            pass
    return _default_connectors()


def _load_profile_state(data_dir: Path, account: Optional[Dict[str, Any]] = None) -> dict:
    pfile = data_dir / "profile_state.json"
    default_state = {
        "knowledge": {"enabled": True, "items": []},
        "mail_ethos": {
            "address": "",
            "workflows": [],
            "approved_senders": [],
            "inbox": [],
        },
        "cloud_browser": {"persist_login": False, "cookies": []},
        "integrations": {"slack": {"connected": False}, "cue_apps": {"telegram": False, "line": False, "apple_messages": False, "webhook": ""}},
        "email_agent": {"configured": False, "address": "", "smtp_host": ""},
        "phone_agent": {"created": False, "name": "Ethos Mobile-01", "status": "stopped"},
        "my_computer": {"local_devices": [], "cloud_computers": []},
        "wallet": {"payments": [], "billing": []},
        "voice_dictionary": [],
        "preferences": {
            "language": "English",
            "appearance": "light",
            "name": "",
            "email": "",
            "user_id": "",
            "avatar_color": "#0d7c66",
        },
        "skill_states": {},
        "custom_skills": [],
    }
    loaded = None
    if pfile.is_file():
        try:
            candidate = json.loads(pfile.read_text(encoding="utf-8"))
            if isinstance(candidate, dict):
                loaded = candidate
        except Exception:
            pass
    if loaded is None:
        loaded = default_state
    else:
        for k, v in default_state.items():
            if k not in loaded:
                loaded[k] = v

    prefs = loaded.get("preferences")
    if not isinstance(prefs, dict):
        prefs = {}
        loaded["preferences"] = prefs
    for key, value in default_state["preferences"].items():
        prefs.setdefault(key, value)

    mail = loaded.get("mail_ethos")
    if not isinstance(mail, dict):
        mail = {}
        loaded["mail_ethos"] = mail
    for key, value in default_state["mail_ethos"].items():
        mail.setdefault(key, list(value) if isinstance(value, list) else value)

    account_email = str((account or {}).get("email") or "").strip()
    account_user_id = str((account or {}).get("user_id") or "").strip()
    if account:
        if account_email and prefs.get("email") in ("", _LEGACY_PROFILE_EMAIL):
            prefs["email"] = account_email
        if account_user_id:
            prefs["user_id"] = account_user_id
        if prefs.get("name") in ("", _LEGACY_PROFILE_NAME):
            prefs["name"] = account_email.split("@", 1)[0] if account_email else "Account"
        if account_email and mail.get("address") in ("", _LEGACY_PROFILE_EMAIL):
            mail["address"] = account_email
        senders = mail.get("approved_senders")
        if account_email and (not isinstance(senders, list) or not senders or senders == [_LEGACY_PROFILE_EMAIL]):
            mail["approved_senders"] = [account_email]
    else:
        # Never expose another person's placeholder identity to local/open sessions.
        if prefs.get("email") == _LEGACY_PROFILE_EMAIL:
            prefs["email"] = ""
        if prefs.get("user_id") == _LEGACY_PROFILE_USER_ID:
            prefs["user_id"] = ""
        if prefs.get("name") in ("", _LEGACY_PROFILE_NAME):
            prefs["name"] = "Local User"

    # Mail Ethos is only an alias for the user's real Email gateway (SMTP/IMAP).
    ea = loaded.get("email_agent")
    if not isinstance(ea, dict):
        ea = {}
        loaded["email_agent"] = ea
    ea_addr = str(ea.get("address") or "").strip()
    ea_smtp = str(ea.get("smtp_host") or "").strip()
    ea_imap = str(ea.get("imap_host") or "").strip()
    ea["configured"] = bool(ea_addr and ea.get("password") and (ea_smtp or ea_imap))
    senders = mail.get("approved_senders")
    if not isinstance(senders, list):
        senders = []
    clean_senders = []
    for sender in senders:
        value = str(sender or "").strip()
        if value and value.lower() != _LEGACY_PROFILE_EMAIL and value not in clean_senders:
            clean_senders.append(value)
    mail["approved_senders"] = clean_senders
    if ea_addr:
        mail["address"] = ea_addr
    elif str(mail.get("address") or "").strip().lower() == _LEGACY_PROFILE_EMAIL:
        mail["address"] = ""
    return loaded


def _save_profile_state(data_dir: Path, state: dict) -> None:
    pfile = data_dir / "profile_state.json"
    pfile.parent.mkdir(parents=True, exist_ok=True)
    temporary = pfile.with_name(f".{pfile.name}.{uuid.uuid4().hex}.tmp")
    try:
        temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temporary, pfile)
    finally:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass


def _sync_profile_knowledge(agent_obj: GeneralAIAgent, state: dict, old_items: Optional[list] = None) -> None:
    """Normalize profile knowledge IDs and atomically rebuild its dedicated search namespace."""
    knowledge = state.setdefault("knowledge", {"enabled": True, "items": []})
    if not isinstance(knowledge, dict):
        knowledge = {"enabled": True, "items": []}
        state["knowledge"] = knowledge
    raw_items = knowledge.get("items", [])
    if not isinstance(raw_items, list):
        raw_items = []
    knowledge["items"] = raw_items
    existing_items = list(old_items or []) + list(raw_items)
    legacy_paths = set()
    for item in existing_items:
        if isinstance(item, dict):
            slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(item.get("title") or "Note")).strip("_") or "note"
            legacy_paths.add(f"knowledge/{slug}.md")

    normalized_items = []
    documents = {}
    used_ids = set()
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "Note").strip() or "Note"
        content = str(item.get("content") or "").strip()
        if not content:
            continue
        raw_id = str(item.get("id") or "")
        item_id = raw_id if re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", raw_id) else uuid.uuid4().hex
        if item_id in used_ids:
            item_id = uuid.uuid4().hex
        used_ids.add(item_id)
        normalized = {**item, "id": item_id, "title": title, "content": content}
        normalized_items.append(normalized)
        if knowledge.get("enabled", True) and item.get("enabled", True):
            documents[f"profile_knowledge/{item_id}.md"] = f"# {title}\n\n{content}"
    knowledge["items"] = normalized_items
    for legacy_path in legacy_paths:
        agent_obj.knowledge_base.index_text(legacy_path, "")
    agent_obj.knowledge_base.replace_namespace("profile_knowledge", documents)


def create_http_server(
    agent: GeneralAIAgent,
    host: str = "127.0.0.1",
    port: int = 8080,
    web_dir: Optional[Path] = None,
    api_keys: Optional[Iterable[str]] = None,
    rate_limit_per_minute: Optional[int] = None,
    enable_cron_worker: bool = True,
    cron_poll_seconds: float = 30.0,
) -> ThreadingHTTPServer:
    resolved_web_dir = (web_dir or Path(__file__).resolve().parent.parent / "web").resolve()

    if api_keys is None:
        raw_keys = os.getenv("AGENT_SERVER_API_KEYS", "")
        resolved_keys = [k.strip() for k in raw_keys.split(",") if k.strip()]
    else:
        resolved_keys = list(api_keys)

    if rate_limit_per_minute is None:
        raw_rl = os.getenv("AGENT_RATE_LIMIT_PER_MINUTE", "60").strip()
        resolved_rl = int(raw_rl) if raw_rl.isdigit() else 60
    else:
        resolved_rl = rate_limit_per_minute

    tenant_manager = TenantManager(default_agent=agent, api_keys=resolved_keys)
    rate_limiter = SlidingWindowRateLimiter(max_requests_per_minute=resolved_rl)
    storage_db = CentralStorageDB(agent.config.data_dir / "central_storage.db")
    cloud_sandbox = CloudSandboxManager(agent.config.data_dir)
    allowed_origins = {
        o.strip().lower().rstrip("/")
        for o in (os.getenv("ETHOS_ALLOWED_ORIGINS") or "").split(",")
        if o.strip()
    }
    hosted_content_headers = {
        # Hosted apps/games are model-generated and must run in an opaque origin
        # without access to the Ethos session cookie or same-origin APIs.
        "Content-Security-Policy": "sandbox allow-scripts allow-forms allow-popups allow-modals allow-downloads",
    }
    pending_confirmations: Dict[str, Dict[str, Any]] = {}
    pending_confirmations_lock = threading.Lock()
    max_pending_confirmations = 64
    max_pending_confirmations_per_tenant = 16

    def _prune_expired_confirmations_locked(now: float) -> None:
        expired_ids = [
            cid
            for cid, record in pending_confirmations.items()
            if float(record.get("expires_at") or 0.0) <= now
        ]
        for cid in expired_ids:
            record = pending_confirmations.pop(cid, None)
            if isinstance(record, dict):
                record["approved"] = False
                record["timed_out"] = True
                event = record.get("event")
                if event is not None:
                    try:
                        event.set()
                    except Exception:
                        pass

    def _reserve_pending_confirmation_locked(record: Dict[str, Any], now: float) -> bool:
        _prune_expired_confirmations_locked(now)
        tenant_key = str(record.get("tenant_id") or "")
        tenant_count = sum(
            1
            for existing in pending_confirmations.values()
            if str(existing.get("tenant_id") or "") == tenant_key
        )
        if tenant_count >= max_pending_confirmations_per_tenant:
            return False
        if len(pending_confirmations) >= max_pending_confirmations:
            return False
        pending_confirmations[record["id"]] = record
        return True

    def _profile_state_for(agent_obj: GeneralAIAgent, uid: str) -> dict:
        account = None
        if uid:
            try:
                account = tenant_manager.account_manager.get_account(uid)
            except Exception:
                account = None
        return _load_profile_state(agent_obj.config.profile_dir, account=account)

    class AgentHTTPHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def _accepts_gzip(self) -> bool:
            return "gzip" in (self.headers.get("Accept-Encoding") or "").lower()

        def _send_bytes(self, status: int, content_type: str, raw: bytes, extra_headers: Optional[Dict[str, str]] = None) -> None:
            body = raw
            compressed = False
            compressible = (
                content_type.startswith("text/")
                or "json" in content_type
                or "javascript" in content_type
                or "svg" in content_type
            )
            if compressible and len(raw) >= 1024 and self._accepts_gzip():
                body = gzip.compress(raw, compresslevel=5)
                compressed = True
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            if compressed:
                self.send_header("Content-Encoding", "gzip")
                self.send_header("Vary", "Accept-Encoding")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _send_json(self, status: int, payload: Any, extra_headers: Optional[Dict[str, str]] = None) -> None:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            body = raw
            compressed = False
            if len(raw) >= 1024 and self._accepts_gzip():
                body = gzip.compress(raw, compresslevel=5)
                compressed = True
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            if compressed:
                self.send_header("Content-Encoding", "gzip")
                self.send_header("Vary", "Accept-Encoding")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _auth_response_payload(self, account: Dict[str, Any]) -> Dict[str, Any]:
            payload = dict(account)
            # Never leak the long-lived API key to browsers by default. Only an
            # explicit non-browser opt-in header may request it in the JSON body.
            if (self.headers.get("X-Request-API-Key") or "").strip() != "1":
                payload.pop("api_key", None)
            return payload

        def _auth_cookie(self, token: str, max_age: int) -> str:
            secure = os.getenv("ETHOS_COOKIE_SECURE", "").lower() in ("1", "true", "yes")
            forwarded_proto = self.headers.get("X-Forwarded-Proto", "").split(",", 1)[0].strip().lower()
            secure = secure or forwarded_proto == "https"
            secure_attr = "; Secure" if secure else ""
            return f"ethos_token={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age={max_age}{secure_attr}"

        def _read_json(self) -> Dict[str, Any]:
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                raise ValueError("Invalid Content-Length header")
            body_limit = 32 * 1024 if self.path.startswith("/api/apps/") and self.path.endswith("/collect") else 20 * 1024 * 1024
            if length < 0 or length > body_limit:
                raise ValueError("Invalid request body size")
            raw = self.rfile.read(length) if length > 0 else b"{}"
            ctype = (self.headers.get("Content-Type") or "").lower()
            if "application/x-www-form-urlencoded" in ctype:
                from urllib.parse import parse_qs
                qs = parse_qs(raw.decode("utf-8", errors="replace"), keep_blank_values=True)
                return {k: (v[0] if len(v) == 1 else v) for k, v in qs.items()}
            if "multipart/form-data" in ctype:
                boundary_match = re.search(r'boundary=(?:"([^"]+)"|([^;\s]+))', ctype)
                if not boundary_match:
                    raise ValueError("Missing multipart boundary")
                boundary = (boundary_match.group(1) or boundary_match.group(2)).encode("latin-1", errors="ignore")
                fields: Dict[str, Any] = {}
                files: List[Dict[str, Any]] = []
                for chunk in raw.split(b"--" + boundary):
                    if not chunk or chunk.startswith(b"--"):
                        continue
                    if chunk.startswith(b"\r\n"):
                        chunk = chunk[2:]
                    if chunk.endswith(b"\r\n"):
                        chunk = chunk[:-2]
                    head, sep, payload = chunk.partition(b"\r\n\r\n")
                    if not sep:
                        continue
                    head_text = head.decode("utf-8", errors="replace")
                    disp_match = re.search(r"content-disposition:[^\r\n]*", head_text, re.IGNORECASE)
                    if not disp_match:
                        continue
                    disp = disp_match.group(0)
                    name_match = re.search(r'\bname="([^"]*)"', disp)
                    if not name_match:
                        continue
                    field_name = name_match.group(1)
                    filename_match = re.search(r'\bfilename="([^"]*)"', disp)
                    if filename_match is not None:
                        ct_match = re.search(r"content-type:\s*([^\r\n]+)", head_text, re.IGNORECASE)
                        files.append({
                            "field": field_name,
                            "filename": filename_match.group(1),
                            "content_type": (ct_match.group(1).strip() if ct_match else "application/octet-stream"),
                            "data": payload,
                        })
                    else:
                        fields[field_name] = payload.decode("utf-8", errors="replace")
                if files:
                    fields["__files"] = files
                return fields
            try:
                data = json.loads(raw.decode("utf-8"))
            except Exception:
                raise ValueError("Malformed JSON payload")
            if not isinstance(data, dict):
                raise ValueError("JSON body must be an object")
            return data

        def _is_admin_request(self) -> bool:
            expected = (os.getenv("ETHOS_ADMIN_TOKEN") or "").strip()
            if not expected:
                return False
            candidates = [self.headers.get("X-Admin-Token", "").strip()]
            auth_hdr = self.headers.get("Authorization", "")
            if auth_hdr.lower().startswith("bearer "):
                candidates.append(auth_hdr[7:].strip())
            key_hdr = self.headers.get("X-API-Key", "").strip()
            if key_hdr:
                candidates.append(key_hdr)
            return any(c and hmac.compare_digest(c, expected) for c in candidates)

        def _host_is_loopback(self) -> bool:
            raw_host = (self.headers.get("Host") or "").strip().lower()
            if not raw_host:
                return False
            host = raw_host
            try:
                parsed = urllib.parse.urlparse(f"//{raw_host}")
                host = (parsed.hostname or "").strip().lower().rstrip(".")
            except Exception:
                host = raw_host.split(":", 1)[0].strip().lower()
            allowed_hosts = {
                h.strip().lower()
                for h in (os.getenv("ETHOS_ALLOWED_HOSTS") or "").split(",")
                if h.strip()
            }
            if host in allowed_hosts or host == "localhost":
                return True
            try:
                return ipaddress.ip_address(host).is_loopback
            except ValueError:
                return False

        def _origin_allowed(self) -> bool:
            origin = (self.headers.get("Origin") or "").strip()
            if not origin:
                return True
            if origin == "null":
                return False
            normalized = origin.lower().rstrip("/")
            if normalized in allowed_origins:
                return True
            try:
                parsed = urllib.parse.urlparse(origin)
                req_host = (self.headers.get("Host") or "").strip().lower()
                return bool(parsed.netloc) and parsed.netloc.lower() == req_host
            except Exception:
                return False

        def _extract_cookie_token(self) -> str:
            raw_cookie = self.headers.get("Cookie", "")
            if not raw_cookie:
                return ""
            try:
                c = SimpleCookie()
                c.load(raw_cookie)
                if "ethos_token" in c:
                    return str(c["ethos_token"].value or "").strip()
            except Exception:
                pass
            return ""

        @staticmethod
        def _is_account_scoped_path(raw_path: str) -> bool:
            """Profile/preference/cron APIs must stay consistent across conversations.

            Conversation agents have isolated data directories for workspace and
            per-task data, but profile state (language, appearance, knowledge,
            projects, scheduled tasks, ...) belongs to the account itself.
            """
            path = urllib.parse.urlparse(raw_path).path
            prefixes = (
                "/api/profile", "/api/cron", "/api/knowledge", "/api/projects",
                "/api/memory", "/api/skills", "/api/browser/cookies",
                "/api/data-controls", "/api/computer", "/api/phone", "/api/wallet",
                "/api/connectors", "/api/integrations", "/api/account",
                "/api/email", "/api/mail-ethos", "/api/settings", "/api/usage",
                "/api/observability", "/api/security", "/api/google",
            )
            return any(path == prefix or path.startswith(prefix + "/") or path == prefix for prefix in prefixes)

        def _project_session_id(self, target_agent: GeneralAIAgent, body: Optional[dict] = None) -> str:
            """Resolve the conversation a project request targets.

            Project routes are account-scoped (profile state lives on the account
            agent), so the account agent's ``session_id`` is only a fallback.
            Prefer the request body, then the query string, then the conversation
            header so concurrent clients and restored sessions target the task the
            user is actually looking at.
            """
            explicit = str((body or {}).get("target_session_id") or "").strip()
            if explicit:
                return explicit
            try:
                query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                from_query = str((query.get("session_id") or [""])[0]).strip()
            except Exception:
                from_query = ""
            if from_query:
                return from_query
            header = str(self.headers.get("X-Conversation-ID", "") or "").strip()
            if header:
                return header
            return str(getattr(target_agent, "session_id", "") or "")

        def _authorize_and_resolve(self, explicit_session: str = "", enforce_rate_limit: bool = True) -> Optional[tuple[str, GeneralAIAgent, Any, str]]:
            if self.path.startswith("/api/admin/"):
                if not self._is_admin_request():
                    self._send_json(403, {"error": "Admin access required."})
                    return None
                admin_agent, admin_lock = tenant_manager.get_agent_and_lock("default")
                return "default", admin_agent, admin_lock, "admin"
            auth_hdr = self.headers.get("Authorization", "")
            key_hdr = self.headers.get("X-API-Key", "")
            if not auth_hdr and not key_hdr:
                ctok = self._extract_cookie_token()
                if ctok:
                    auth_hdr = f"Bearer {ctok}"

            ok, matched_key = tenant_manager.authenticate(auth_hdr, key_hdr)
            if not ok:
                self._send_json(401, {"error": "Unauthorized: valid Bearer token or X-API-Key required."})
                return None
            if not matched_key and not self._host_is_loopback():
                self._send_json(403, {"error": "Non-loopback Host header rejected in local_open mode."})
                return None

            hdr_tenant = self.headers.get("X-Session-ID") or self.headers.get("X-Tenant-ID") or ""
            tenant_id = tenant_manager.resolve_tenant_id(
                explicit_id=hdr_tenant,
                matched_key=matched_key,
            )
            allowed, retry_after = (
                (True, 0) if (self.path == "/api/chat/cancel" or not enforce_rate_limit)
                else rate_limiter.allow(tenant_id)
            )
            if not allowed:
                self._send_json(
                    429,
                    {"error": f"Rate limit exceeded. Try again in {retry_after}s."},
                    extra_headers={"Retry-After": str(retry_after)},
                )
                return None

            user_id = matched_key.split(":", 1)[1] if matched_key.startswith("user:") else ""
            target_agent, target_lock = tenant_manager.get_agent_and_lock(tenant_id)
            if self._is_account_scoped_path(self.path):
                return tenant_id, target_agent, target_lock, user_id
            conversation_id = explicit_session.strip()
            request_parts = [part for part in urllib.parse.urlparse(self.path).path.split("/") if part]
            if (not conversation_id and len(request_parts) >= 3
                    and request_parts[0] in ("apps", "games")
                    and re.fullmatch(r"[a-f0-9]{12}", request_parts[1])):
                conversation_id = request_parts[1]
            ref_parts = []
            try:
                ref_path = urllib.parse.urlparse(self.headers.get("Referer", "")).path
                ref_parts = [part for part in ref_path.split("/") if part]
            except Exception:
                pass
            if (not conversation_id and len(ref_parts) >= 3
                    and ref_parts[0] in ("apps", "games")
                    and re.fullmatch(r"[a-f0-9]{12}", ref_parts[1])):
                conversation_id = ref_parts[1]
            if not conversation_id:
                conversation_id = self.headers.get("X-Conversation-ID", "").strip()
            if not conversation_id:
                try:
                    query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                    conversation_id = str((query.get("conversation_id") or [""])[0]).strip()
                except Exception:
                    conversation_id = ""
            if not conversation_id:
                conversation_id = target_agent.session_id
            try:
                target_agent, target_lock = tenant_manager.get_conversation_agent(tenant_id, conversation_id)
            except (KeyError, ValueError):
                self._send_json(404, {"error": "Conversation not found"})
                return None
            return tenant_id, target_agent, target_lock, user_id

        def _check_user_quota(self, user_id: str) -> bool:
            if not user_id:
                return True
            ok, _ = tenant_manager.account_manager.check_quota(user_id)
            if not ok:
                self._send_json(402, {"error": "Token quota exceeded. Please upgrade your plan."})
                return False
            return True

        def _check_budget(self, tenant_id: str, target_agent_obj: GeneralAIAgent, lock: threading.RLock, user_id: str) -> bool:
            with lock:
                pstate = _profile_state_for(target_agent_obj, user_id)
                limit = float((pstate.get("wallet") or {}).get("budget_limit_usd") or 0.0)
            cost = float(tenant_manager.tenant_usage_summary(tenant_id).get("estimated_cost_usd", 0.0) or 0.0)
            if limit > 0 and cost >= limit:
                self._send_json(402, {
                    "error": f"Monthly budget limit reached (${limit:.2f}). Increase or reset the budget in Wallet to continue.",
                    "budget_exceeded": True,
                    "budget_limit_usd": limit,
                    "estimated_cost_usd": round(cost, 6),
                })
                return False
            return True

        def do_OPTIONS(self) -> None:
            self.send_response(204)
            self.send_header("Allow", "GET, POST, OPTIONS")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_GET(self) -> None:
            if self.path.startswith("/api/google/callback"):
                parsed = urllib.parse.urlparse(self.path)
                qs = urllib.parse.parse_qs(parsed.query)
                code = (qs.get("code") or [""])[0].strip()
                state = (qs.get("state") or ["default"])[0].strip()
                if not code:
                    self._send_json(400, {"error": "Missing OAuth code"})
                    return
                target_agent, target_lock = tenant_manager.get_agent_and_lock(state)
                try:
                    with target_lock:
                        target_agent.google_client.exchange_code(code)
                    html_ok = (
                        "<html lang='ar' dir='rtl'><body style='font-family:sans-serif;text-align:center;padding:40px;'>"
                        "<h2>✓ تم ربط حساب Google بنجاح!</h2>"
                        "<p>يمكنك إغلاق هذه النافذة والعودة لمحادثة الوكيل.</p>"
                        "</body></html>"
                    ).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(html_ok)))
                    self.end_headers()
                    self.wfile.write(html_ok)
                except Exception as exc:
                    self._send_json(400, {"error": f"Google OAuth failed: {exc}"})
                return

            if self.path == "/favicon.ico":
                self.send_response(204)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if self.path == "/manifest.json":
                manifest = {
                    "name": "Ethos AI Agent",
                    "short_name": "Ethos",
                    "start_url": "/",
                    "display": "standalone",
                    "background_color": "#f6f6f7",
                    "theme_color": "#111827",
                    "icons": [
                        {"src": "/icon.svg", "sizes": "any", "type": "image/svg+xml", "purpose": "any maskable"}
                    ],
                }
                self._send_json(200, manifest)
                return
            if self.path == "/sw.js":
                sw_code = (
                    "self.addEventListener('install', () => self.skipWaiting());\n"
                    "self.addEventListener('activate', (e) => e.waitUntil(self.clients.claim()));\n"
                    "self.addEventListener('fetch', (e) => { if (e.request.method === 'GET') e.respondWith(fetch(e.request).catch(() => caches.match(e.request))); });\n"
                ).encode("utf-8")
                self._send_bytes(200, "application/javascript; charset=utf-8", sw_code)
                return
            if self.path == "/icon.svg":
                svg_bytes = (
                    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128">'
                    '<rect width="128" height="128" fill="#FFFFFF"/>'
                    '<circle cx="64" cy="64" r="36" fill="#0A0A0A"/>'
                    '<path d="M47 43h34v10H58v6h18v10H58v6h23v10H47z" fill="#FFFFFF"/>'
                    '</svg>'
                ).encode("utf-8")
                self._send_bytes(200, "image/svg+xml; charset=utf-8", svg_bytes)
                return
            if self.path == "/healthz":
                self._send_json(
                    200,
                    {
                        "status": "ok",
                        "version": ETHOS_VERSION,
                        "provider": agent.config.provider,
                        "model": agent.config.model,
                    },
                )
                return

            public_path = urllib.parse.urlparse(self.path).path
            if public_path.startswith("/api/public/share/"):
                token = public_path[len("/api/public/share/"):].strip("/")
                item = None
                if re.fullmatch(r"[A-Za-z0-9_-]{8,96}", token):
                    item = tenant_manager.find_public_session(token)
                if not item:
                    self._send_json(404, {"error": "Shared conversation not found or sharing is disabled."})
                    return
                self._send_json(200, item, extra_headers={"Cache-Control": "no-store"})
                return

            if self.path == "/" or self.path == "/index.html":
                index_file = resolved_web_dir / "index.html"
                if index_file.is_file():
                    data = index_file.read_bytes()
                    self._send_bytes(200, "text/html; charset=utf-8", data, extra_headers={
                        "Cache-Control": "no-store",
                        "X-Frame-Options": "DENY",
                        "Referrer-Policy": "same-origin",
                    })
                    return
                self._send_json(404, {"error": "Web UI not found"})
                return
            if self.path.split("?", 1)[0] == "/assets/marked.umd.js":
                asset = resolved_web_dir / "vendor" / "marked.umd.js"
                if asset.is_file():
                    self._send_bytes(200, "application/javascript; charset=utf-8", asset.read_bytes(), extra_headers={"Cache-Control": "no-cache"})
                else:
                    self._send_json(404, {"error": "Asset not found"})
                return

            if self.path == "/design-studio":
                raw_html = DESIGN_STUDIO_HTML.encode("utf-8")
                self._send_bytes(200, "text/html; charset=utf-8", raw_html)
                return
            if self.path == "/admin":
                if not self._is_admin_request():
                    self._send_json(403, {"error": "Admin access required."})
                    return
                raw_a = ADMIN_PORTAL_HTML.encode("utf-8")
                self._send_bytes(200, "text/html; charset=utf-8", raw_a, extra_headers={"Cache-Control": "no-store"})
                return
            if self.path.startswith("/apps/"):
                parsed_apps = urllib.parse.urlparse(self.path)
                sub = parsed_apps.path[len("/apps/"):]
                parts = [part for part in sub.split("/") if part]
                if len(parts) >= 2 and re.fullmatch(r"[a-f0-9]{12}", parts[0]):
                    # Conversation apps are private and mounted under their
                    # conversation ID so relative assets resolve to that agent.
                    resolved = self._authorize_and_resolve(enforce_rate_limit=False)
                    if resolved is None:
                        return
                    tenant_id = resolved[0]
                    try:
                        pub_agent, pub_lock = tenant_manager.get_conversation_agent(tenant_id, parts[0])
                    except (KeyError, ValueError):
                        self._send_json(404, {"error": "Hosted app not found"})
                        return
                    slug = parts[1].strip()
                    rel = "/".join(parts[2:])
                else:
                    slug = parts[0].strip() if parts else ""
                    resolved = self._authorize_and_resolve(enforce_rate_limit=False)
                    if resolved is None:
                        return
                    pub_agent, pub_lock = resolved[1], resolved[2]
                    rel = "/".join(parts[1:])
                with pub_lock:
                    resolved_app = pub_agent.webapp_host.resolve_app_file(slug, rel) if slug else None
                if not resolved_app:
                    self._send_json(404, {"error": "Hosted app or file not found"})
                    return
                fpath, mime = resolved_app
                if mime == "text/html":
                    try:
                        with pub_lock:
                            pub_agent.webapp_host.record_event(
                                slug=slug,
                                event_type="pageview",
                                path="/" + rel.lstrip("/"),
                                referrer=self.headers.get("Referer", ""),
                                user_agent=self.headers.get("User-Agent", ""),
                            )
                    except Exception:
                        pass
                data = fpath.read_bytes()
                ctype = f"{mime}; charset=utf-8" if mime.startswith("text/") or "json" in mime or "javascript" in mime else mime
                self._send_bytes(200, ctype, data, extra_headers=hosted_content_headers)
                return
            if self.path.startswith("/games/"):
                parsed_games = urllib.parse.urlparse(self.path)
                sub = parsed_games.path[len("/games/"):]
                segs = [part for part in sub.split("/") if part]
                if len(segs) >= 2 and re.fullmatch(r"[a-f0-9]{12}", segs[0]):
                    resolved = self._authorize_and_resolve(enforce_rate_limit=False)
                    if resolved is None:
                        return
                    try:
                        pub_agent, pub_lock = tenant_manager.get_conversation_agent(resolved[0], segs[0])
                    except (KeyError, ValueError):
                        self._send_json(404, {"error": "Game not found"})
                        return
                    slug = segs[1].strip()
                    rel = "/".join(segs[2:])
                else:
                    resolved = self._authorize_and_resolve(enforce_rate_limit=False)
                    if resolved is None:
                        return
                    slug = segs[0].strip() if segs else ""
                    pub_agent, pub_lock = resolved[1], resolved[2]
                    rel = "/".join(segs[1:])
                with pub_lock:
                    resolved_g = pub_agent.game_sandbox.resolve_game_file(slug, rel) if slug else None
                if not resolved_g:
                    self._send_json(404, {"error": "Game or file not found"})
                    return
                fpath, mime = resolved_g
                data = fpath.read_bytes()
                ctype = f"{mime}; charset=utf-8" if mime.startswith("text/") or "json" in mime or "javascript" in mime else mime
                self._send_bytes(200, ctype, data, extra_headers=hosted_content_headers)
                return
            if self.path == "/api/auth/me":
                auth_hdr = self.headers.get("Authorization", "")
                key_hdr = self.headers.get("X-API-Key", "")
                if not auth_hdr and not key_hdr:
                    ctok = self._extract_cookie_token()
                    if ctok:
                        auth_hdr = f"Bearer {ctok}"
                ok, matched_key = tenant_manager.authenticate(auth_hdr, key_hdr)
                if not ok:
                    self._send_json(200, {"authenticated": False, "mode": "signed_out", "user": None})
                    return
                if not matched_key:
                    if not self._host_is_loopback():
                        self._send_json(403, {"error": "Non-loopback Host header rejected in local_open mode."})
                        return
                    self._send_json(200, {"authenticated": True, "mode": "local_open", "user": None})
                    return
                if matched_key.startswith("user:"):
                    uid = matched_key.split(":", 1)[1]
                    acct = tenant_manager.account_manager.get_account(uid)
                    self._send_json(200, {"authenticated": True, "mode": "account", "user": acct})
                    return
                self._send_json(200, {"authenticated": True, "mode": "api_key", "user": {"email": "api-key-user", "plan": "enterprise"}})
                return

            resolved = self._authorize_and_resolve(
                enforce_rate_limit=not self.path.startswith("/api/files/download")
            )
            if resolved is None:
                return
            _, target_agent, target_lock, user_id = resolved

            if self.path == "/api/email/status":
                with target_lock:
                    pstate = _profile_state_for(target_agent, user_id)
                    ea = pstate.get("email_agent") or {}
                    me = pstate.get("mail_ethos") or {}

                def _port(value: Any, default: int) -> int:
                    try:
                        return int(value or default)
                    except (TypeError, ValueError):
                        return default

                address = str(ea.get("address") or "").strip()
                smtp_host = str(ea.get("smtp_host") or "").strip()
                imap_host = str(ea.get("imap_host") or "").strip()
                has_password = bool(ea.get("password"))
                inbox = ea.get("inbox") or []
                self._send_json(200, {
                    "ok": True,
                    "configured": bool(address and has_password and (smtp_host or imap_host)),
                    "address": address,
                    "smtp_host": smtp_host,
                    "smtp_port": _port(ea.get("smtp_port"), 465),
                    "imap_host": imap_host,
                    "imap_port": _port(ea.get("imap_port"), 993),
                    "has_password": has_password,
                    "inbox_count": len(inbox) if isinstance(inbox, list) else 0,
                    "mail_ethos_address": str(me.get("address") or address),
                    "trigger_mode": "local_agent_task",
                })
                return
            if self.path == "/api/commands":
                self._send_json(200, {"ok": True, "commands": SLASH_COMMANDS})
                return
            if self.path.startswith("/api/templates"):
                qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                cat = (qs.get("category") or [""])[0]
                mgr = TaskTemplatesManager(target_agent.config.data_dir)
                self._send_json(200, {"ok": True, "templates": mgr.list_templates(category=cat)})
                return
            if self.path == "/api/sandboxes":
                self._send_json(200, {
                    "ok": True,
                    "docker_available": cloud_sandbox.docker_available(),
                    "e2b_configured": cloud_sandbox.e2b_enabled(),
                    "preferred_provider": cloud_sandbox.preferred_provider,
                    "sandboxes": cloud_sandbox.list_sandboxes(tenant_id=resolved[0]),
                })
                return
            if self.path == "/api/system/storage-stats":
                self._send_json(200, {"ok": True, "storage": storage_db.get_stats()})
                return
            if self.path == "/api/tools":
                self._send_json(200, {"tools": [t.name for t in target_agent.tools.list_tools()]})
                return
            if self.path == "/api/skills":
                with target_lock:
                    pstate = _profile_state_for(target_agent, user_id)
                    sstates = pstate.get("skill_states", {})
                    custom = pstate.get("custom_skills", [])
                    skills_list = []
                    custom_names = {str(cs.get("name", "")).strip().lower() for cs in custom if cs.get("name")}
                    seen = set()
                    for cs in custom:
                        cname = str(cs.get("name", "Custom Skill")).strip()
                        seen.add(cname.lower())
                        skills_list.append({
                            "name": cname,
                            "description": cs.get("description", ""),
                            "category": cs.get("category", "Personal"),
                            "enabled": sstates.get(cname, True),
                            "updated_at": cs.get("updated_at", "Dec 5, 2026"),
                        })
                    for s in target_agent.skill_manager.list_skills():
                        if s.name.lower() in seen or s.name.lower() in custom_names:
                            continue
                        seen.add(s.name.lower())
                        skills_list.append({
                            "name": s.name,
                            "description": s.description,
                            "category": "Official",
                            "enabled": sstates.get(s.name, True),
                            "updated_at": "Dec 5, 2026",
                        })
                self._send_json(200, {"skills": skills_list})
                return
            if self.path == "/api/browser/cookies":
                with target_lock:
                    pstate = _profile_state_for(target_agent, user_id)
                    cookies = target_agent.browser.list_cookies() if hasattr(target_agent, "browser") else []
                    persist = bool(pstate.get("cloud_browser", {}).get("persist_login", False))
                self._send_json(200, {"persist_login": persist, "cookies": cookies})
                return
            if self.path == "/api/data-controls":
                with target_lock:
                    sessions = target_agent.session_store.list_sessions(include_archived=True)
                    ws = target_agent.config.workspace_dir.resolve()
                    all_files = []
                    for fp in sorted(ws.rglob("*")):
                        if fp.is_file() and ".browser_state" not in fp.parts:
                            rel = str(fp.relative_to(ws))
                            all_files.append({"name": rel, "size": fp.stat().st_size})
                    shared_tasks = [
                        s for s in sessions
                        if s.get("share_mode") == "public" or len(target_agent.session_store.get_collaborators(s.get("session_id") or s.get("id") or "")) > 0
                    ]
                    archived_tasks = [s for s in sessions if s.get("archived")]
                    hosted_apps = target_agent.webapp_host.list_apps() if hasattr(target_agent, "webapp_host") else []
                    deployed_websites = [
                        {
                            "name": app.get("slug", ""),
                            "slug": app.get("slug", ""),
                            "title": app.get("title") or app.get("slug") or "",
                            "entry_url": app.get("entry_url", ""),
                            "root_dir": app.get("root_dir", ""),
                            "published": bool(app.get("published")),
                        }
                        for app in hosted_apps
                        if app.get("published")
                    ]
                    code_exts = (
                        ".py", ".js", ".jsx", ".ts", ".tsx", ".java", ".kt", ".go", ".rs",
                        ".rb", ".php", ".c", ".cpp", ".cs", ".sh",
                    )
                    code_files = [f for f in all_files if f["name"].lower().endswith(code_exts)]
                self._send_json(200, {
                    "shared_tasks": shared_tasks,
                    "archived_tasks": archived_tasks,
                    "workspace_files": all_files,
                    "shared_files": all_files,
                    "deployed_websites": deployed_websites,
                    "code_files": code_files,
                    "apps": code_files,
                })
                return
            if self.path == "/api/computer/status":
                with target_lock:
                    pstate = _profile_state_for(target_agent, user_id)
                    telemetry = SystemDeviceManager.get_host_telemetry(getattr(target_agent, "execution_backend", None))
                    mc = pstate.get("my_computer", {"local_devices": [], "cloud_computers": []})
                self._send_json(200, {"telemetry": telemetry, "my_computer": mc})
                return
            if self.path == "/api/phone/devices":
                info = SystemDeviceManager.inspect_adb_devices()
                self._send_json(200, info)
                return
            if self.path == "/api/wallet":
                with target_lock:
                    pstate = _profile_state_for(target_agent, user_id)
                    raw_w = pstate.get("wallet", {"payments": [], "billing": [], "budget_limit_usd": 0.0})
                    w = dict(raw_w) if isinstance(raw_w, dict) else {}
                    tsum = dict(target_agent.telemetry.summary()) if hasattr(target_agent, "telemetry") else {}
                    acct = tenant_manager.account_manager.get_account(user_id) if user_id else None
                tenant_usage = tenant_manager.tenant_usage_summary(resolved[0])
                tsum["estimated_cost_usd"] = tenant_usage["estimated_cost_usd"]
                tsum["total_tokens"] = tenant_usage["total_tokens"]
                tsum["llm_calls"] = tenant_usage["llm_calls"]
                limit = float(w.get("budget_limit_usd") or 0.0)
                cost = float(tsum.get("estimated_cost_usd", 0.0) or 0.0)
                w["budget_limit_usd"] = limit
                w["budget_enforced"] = True
                if limit > 0:
                    w["budget_remaining_usd"] = round(max(0.0, limit - cost), 6)
                    w["budget_exceeded"] = cost >= limit
                else:
                    w["budget_remaining_usd"] = None
                    w["budget_exceeded"] = False
                self._send_json(200, {"wallet": w, "telemetry": tsum, "account": acct})
                return
            if self.path.startswith("/api/files/read"):
                parsed = urllib.parse.urlparse(self.path)
                qs = urllib.parse.parse_qs(parsed.query)
                rel_name = (qs.get("name") or qs.get("path") or [""])[0].strip()
                if not rel_name:
                    self._send_json(400, {"error": "name query parameter is required"})
                    return
                with target_lock:
                    ws = target_agent.config.workspace_dir.resolve()
                    target = (ws / rel_name).resolve()
                    if not target.is_relative_to(ws) or not target.is_file():
                        self._send_json(404, {"error": "File not found"})
                        return
                    content = target.read_text(encoding="utf-8", errors="replace")
                self._send_json(200, {
                    "name": rel_name,
                    "content": content,
                    "is_html": rel_name.lower().endswith((".html", ".htm")),
                    "size": len(content),
                })
                return
            if self.path.startswith("/apps/"):
                sub = self.path.split("?", 1)[0][len("/apps/"):]
                parts = sub.split("/", 1)
                slug = parts[0].strip()
                rel = parts[1] if len(parts) > 1 else ""
                with target_lock:
                    resolved = target_agent.webapp_host.resolve_app_file(slug, rel) if slug else None
                if not resolved:
                    self._send_json(404, {"error": "Hosted app or file not found"})
                    return
                fpath, mime = resolved
                if mime == "text/html":
                    try:
                        with target_lock:
                            target_agent.webapp_host.record_event(
                                slug=slug,
                                event_type="pageview",
                                path="/" + rel.lstrip("/"),
                                referrer=self.headers.get("Referer", ""),
                                user_agent=self.headers.get("User-Agent", ""),
                            )
                    except Exception:
                        pass
                data = fpath.read_bytes()
                ctype = f"{mime}; charset=utf-8" if mime.startswith("text/") or "json" in mime or "javascript" in mime else mime
                self._send_bytes(200, ctype, data, extra_headers=hosted_content_headers)
                return
            if self.path == "/design-studio":
                raw_html = DESIGN_STUDIO_HTML.encode("utf-8")
                self._send_bytes(200, "text/html; charset=utf-8", raw_html)
                return
            if self.path.startswith("/games/"):
                sub = self.path.split("?", 1)[0][len("/games/"):]
                segs = sub.split("/", 1)
                slug = segs[0].strip()
                rel = segs[1] if len(segs) > 1 else ""
                with target_lock:
                    resolved = target_agent.game_sandbox.resolve_game_file(slug, rel) if slug else None
                if not resolved:
                    self._send_json(404, {"error": "Game or file not found"})
                    return
                fpath, mime = resolved
                data = fpath.read_bytes()
                ctype = f"{mime}; charset=utf-8" if mime.startswith("text/") or "json" in mime or "javascript" in mime else mime
                self._send_bytes(200, ctype, data, extra_headers=hosted_content_headers)
                return
            if self.path == "/admin":
                if not self._is_admin_request():
                    self._send_json(403, {"error": "Admin access required."})
                    return
                raw_a = ADMIN_PORTAL_HTML.encode("utf-8")
                self._send_bytes(200, "text/html; charset=utf-8", raw_a, extra_headers={"Cache-Control": "no-store"})
                return
            if self.path == "/api/admin/overview":
                if not self._is_admin_request():
                    self._send_json(403, {"error": "Admin access required."})
                    return
                with target_lock:
                    ov = target_agent.billing_portal.get_admin_overview(target_agent)
                    registered = tenant_manager.account_manager.list_accounts()
                    plans = ov.get("plans")
                    if isinstance(plans, dict):
                        for plan_name, cfg in plans.items():
                            if isinstance(cfg, dict) and plan_name in PLAN_QUOTAS:
                                cfg["account_token_quota"] = PLAN_QUOTAS[plan_name]
                    ov["registered_accounts"] = registered
                    ov["registered_accounts_count"] = len(registered)
                    def_bill = target_agent.billing_portal.get_account_billing("default")
                self._send_json(200, {"ok": True, "overview": ov, "default_billing": def_bill})
                return
            if self.path == "/api/mobile-apps":
                with target_lock:
                    apps = target_agent.mobile_builder.list_apps()
                self._send_json(200, {"ok": True, "mobile_apps": apps})
                return
            if self.path == "/api/hub/connectors":
                with target_lock:
                    conns = target_agent.connectors_hub.list_connectors()
                    mcps = target_agent.connectors_hub.list_mcp_servers()
                self._send_json(200, {"ok": True, **conns, "mcp_servers": mcps})
                return
            if self.path == "/api/browser-ext/tabs":
                with target_lock:
                    sessions = target_agent.browser_ext_bridge.list_sessions()
                    actions = target_agent.browser_ext_bridge.list_actions()
                self._send_json(200, {"ok": True, "sessions": sessions, "actions": actions[-30:]})
                return
            if self.path.startswith("/api/browser-ext/poll"):
                from urllib.parse import urlparse, parse_qs
                qs = parse_qs(urlparse(self.path).query)
                eid = (qs.get("ext_id", [""])[0] or "").strip()
                with target_lock:
                    pending = target_agent.browser_ext_bridge.poll_pending(eid) if eid else []
                self._send_json(200, {"ok": True, "actions": pending})
                return
            if self.path == "/api/desktop/nodes":
                with target_lock:
                    nodes = target_agent.desktop_daemon.list_nodes()
                    cmds = target_agent.desktop_daemon.list_commands()
                self._send_json(200, {"ok": True, "nodes": nodes, "commands": cmds[-30:]})
                return
            if self.path.startswith("/api/desktop/poll"):
                from urllib.parse import urlparse, parse_qs
                qs = parse_qs(urlparse(self.path).query)
                nid = (qs.get("node_id", [""])[0] or "").strip()
                with target_lock:
                    pending = target_agent.desktop_daemon.poll_pending(nid) if nid else []
                self._send_json(200, {"ok": True, "commands": pending})
                return
            if self.path == "/api/games":
                with target_lock:
                    games = target_agent.game_sandbox.list_games()
                self._send_json(200, {"ok": True, "games": games})
                return
            if self.path.startswith("/api/games/") and self.path.endswith("/scores"):
                segs = [s for s in self.path.split("/") if s]
                if len(segs) == 4 and segs[0] == "api" and segs[1] == "games" and segs[3] == "scores":
                    slug = segs[2]
                    try:
                        with target_lock:
                            scores = target_agent.game_sandbox.get_leaderboard(slug)
                        self._send_json(200, {"ok": True, "slug": slug, "scores": scores})
                    except Exception as exc:
                        self._send_json(400, {"error": str(exc)})
                    return
            if self.path == "/api/video-timelines":
                with target_lock:
                    tls = target_agent.video_timeline.list_timelines()
                self._send_json(200, {"ok": True, "timelines": tls})
                return
            if self.path.startswith("/api/video-timelines/"):
                tid = self.path[len("/api/video-timelines/"):].strip("/")
                with target_lock:
                    tl = target_agent.video_timeline.get_timeline(tid)
                if not tl:
                    self._send_json(404, {"error": "Timeline not found"})
                    return
                self._send_json(200, {"ok": True, "timeline": tl})
                return
            if self.path == "/api/canvas":
                with target_lock:
                    canvases = target_agent.design_canvas.list_canvases()
                self._send_json(200, {"ok": True, "canvases": canvases})
                return
            if self.path.startswith("/api/canvas/"):
                from urllib.parse import urlparse, parse_qs
                pu = urlparse(self.path)
                cid = pu.path[len("/api/canvas/"):].strip("/")
                qs = parse_qs(pu.query)
                fmt = (qs.get("format", ["json"])[0] or "json").lower()
                with target_lock:
                    canvas = target_agent.design_canvas.get_canvas(cid)
                    svg = target_agent.design_canvas.render_svg(cid) if canvas else None
                if not canvas:
                    self._send_json(404, {"error": "Canvas not found"})
                    return
                if fmt == "svg":
                    raw_s = (svg or "").encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "image/svg+xml; charset=utf-8")
                    self.send_header("Content-Length", str(len(raw_s)))
                    self.end_headers()
                    self.wfile.write(raw_s)
                    return
                self._send_json(200, {"ok": True, "canvas": canvas, "svg": svg})
                return
            if self.path == "/api/apps":
                with target_lock:
                    apps = target_agent.webapp_host.list_apps()
                self._send_json(200, {"ok": True, "apps": apps})
                return
            if self.path == "/api/previews":
                self._send_json(200, {"previews": target_agent.public_previews.list()})
                return
            if self.path.startswith("/api/apps/") and "/analytics" in self.path:
                from urllib.parse import urlparse, parse_qs
                parsed_u = urlparse(self.path)
                segs = [s for s in parsed_u.path.split("/") if s]
                if len(segs) == 4 and segs[0] == "api" and segs[1] == "apps" and segs[3] == "analytics":
                    slug = segs[2]
                    qs = parse_qs(parsed_u.query)
                    fmt = (qs.get("format", ["json"])[0] or "json").strip().lower()
                    try:
                        with target_lock:
                            if fmt == "csv":
                                csv_txt = target_agent.webapp_host.export_leads_csv(slug)
                                raw_b = csv_txt.encode("utf-8")
                                self.send_response(200)
                                self.send_header("Content-Type", "text/csv; charset=utf-8")
                                self.send_header("Content-Disposition", f'attachment; filename="{slug}_leads.csv"')
                                self.send_header("Content-Length", str(len(raw_b)))
                                self.end_headers()
                                self.wfile.write(raw_b)
                                return
                            res = target_agent.webapp_host.get_analytics(slug)
                        self._send_json(200, {"ok": True, **res})
                    except Exception as exc:
                        self._send_json(400, {"error": str(exc)})
                    return
            if self.path.startswith("/api/apps/") and "/db" in self.path:
                from urllib.parse import urlparse, parse_qs
                parsed_u = urlparse(self.path)
                segs = [s for s in parsed_u.path.split("/") if s]
                if len(segs) == 4 and segs[0] == "api" and segs[1] == "apps" and segs[3] == "db":
                    slug = segs[2]
                    qs = parse_qs(parsed_u.query)
                    table = (qs.get("table", ["app_kv"])[0] or "app_kv").strip()
                    limit = int((qs.get("limit", ["100"])[0] or "100"))
                    try:
                        with target_lock:
                            res = target_agent.webapp_host.db_query(slug=slug, table=table, limit=limit)
                        self._send_json(200, {"ok": True, **res})
                    except Exception as exc:
                        self._send_json(400, {"error": str(exc)})
                    return
            if self.path == "/api/automations":
                with target_lock:
                    rules = target_agent.automation_engine.list_rules()
                self._send_json(200, {"ok": True, "rules": rules})
                return
            if self.path == "/api/cascade/status":
                with target_lock:
                    report = dict(getattr(target_agent, "last_cascade_report", {}) or {})
                    skills_meta = [
                        {"name": s.name, "description": s.description, "triggers": s.triggers}
                        for s in target_agent.skill_manager.list_skills()
                    ]
                self._send_json(200, {"ok": True, "last_cascade": report, "skills": skills_meta})
                return
            if self.path.startswith("/api/projects/") and self.path.endswith("/memory"):
                segs = [s for s in self.path.split("/") if s]
                if len(segs) == 4 and segs[0] == "api" and segs[1] == "projects" and segs[3] == "memory":
                    pid = segs[2]
                    with target_lock:
                        items = target_agent.project_memory.recall(pid, limit=30)
                    self._send_json(200, {"ok": True, "project_id": pid, "items": items})
                    return
            if urllib.parse.urlparse(self.path).path == "/api/projects":
                with target_lock:
                    pstate = _profile_state_for(target_agent, user_id)
                    projs = pstate.get("projects", [])
                    smap = pstate.get("session_projects", {})
                    active_id = smap.get(self._project_session_id(target_agent), "")
                self._send_json(200, {"ok": True, "projects": projs, "session_projects": smap, "active_project_id": active_id})
                return
            if self.path == "/api/subagents":
                with target_lock:
                    runs = list(getattr(target_agent, "subagent_runs", []))
                self._send_json(200, {"subagents": runs})
                return
            if self.path == "/api/profile/state":
                with target_lock:
                    pstate = _profile_state_for(target_agent, user_id)
                    knowledge = pstate.get("knowledge") or {}
                    items = knowledge.get("items", []) if isinstance(knowledge, dict) else []
                    if not isinstance(items, list):
                        items = []
                    needs_migration = (
                        not isinstance(knowledge, dict)
                        or not isinstance(knowledge.get("items", []), list)
                        or any(not isinstance(item, dict) or not item.get("id") for item in items)
                    )
                    if needs_migration:
                        try:
                            _sync_profile_knowledge(target_agent, pstate)
                            _save_profile_state(target_agent.config.profile_dir, pstate)
                        except Exception as exc:
                            self._send_json(500, {"error": f"Could not migrate knowledge: {_safe_err(exc)}"})
                            return
                safe_state = json.loads(json.dumps(pstate))
                ea = safe_state.get("email_agent", {})
                if "password" in ea:
                    ea["has_password"] = bool(ea.pop("password"))
                self._send_json(200, safe_state)
                return
            if self.path == "/api/memory":
                with target_lock:
                    mem = target_agent.memory_store.format_for_prompt()
                    ltm = target_agent.long_term_memory
                    payload = {
                        "memory": mem,
                        "facts": ltm.search("", limit=100),
                        "episodes": ltm.list_episodes(limit=30),
                        "stats": ltm.stats(),
                    }
                self._send_json(200, payload)
                return
            if urllib.parse.urlparse(self.path).path == "/api/memory/search":
                parsed_mem = urllib.parse.urlparse(self.path)
                params = urllib.parse.parse_qs(parsed_mem.query)
                query = str((params.get("q") or [""])[0]).strip()
                since = str((params.get("since") or [""])[0]).strip()
                until = str((params.get("until") or [""])[0]).strip()
                scope = str((params.get("scope") or [""])[0]).strip().lower()
                project_id = str((params.get("project_id") or [""])[0]).strip()
                try:
                    limit = max(1, min(50, int((params.get("limit") or ["10"])[0])))
                except ValueError:
                    limit = 10
                with target_lock:
                    ltm = target_agent.long_term_memory
                    facts = ltm.search(
                        query, scope=scope, project_id=project_id if project_id else None,
                        since=since, until=until, limit=limit, touch=True,
                    )
                    episodes = ltm.search_episodes(
                        query, since=since, until=until,
                        project_id=project_id if project_id else None, limit=limit,
                    )
                self._send_json(200, {"ok": True, "query": query, "facts": facts, "episodes": episodes})
                return
            if urllib.parse.urlparse(self.path).path == "/api/knowledge/search":
                params = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                query = str((params.get("q") or [""])[0]).strip()
                if not query:
                    self._send_json(400, {"error": "q is required"})
                    return
                with target_lock:
                    pstate = _profile_state_for(target_agent, user_id)
                    knowledge = pstate.get("knowledge") or {}
                    items = knowledge.get("items", []) if isinstance(knowledge, dict) else []
                    if not isinstance(items, list):
                        items = []
                    needs_migration = (
                        not isinstance(knowledge, dict)
                        or not isinstance(knowledge.get("items", []), list)
                        or any(not isinstance(item, dict) or not item.get("id") for item in items)
                    )
                    if needs_migration:
                        try:
                            _sync_profile_knowledge(target_agent, pstate)
                            _save_profile_state(target_agent.config.profile_dir, pstate)
                            knowledge = pstate.get("knowledge") or {}
                            items = knowledge.get("items", []) if isinstance(knowledge, dict) else []
                        except Exception as exc:
                            self._send_json(500, {"error": f"Could not migrate knowledge: {_safe_err(exc)}"})
                            return
                    active = {
                        str(item.get("id")): item
                        for item in items
                        if isinstance(item, dict) and item.get("id") and item.get("enabled", True)
                    } if knowledge.get("enabled", True) else {}
                    hits = target_agent.knowledge_base.search(
                        query, limit=10, path_prefix="profile_knowledge/"
                    ) if active else []
                results = []
                seen_ids = set()
                for hit in hits:
                    item_id = str(hit.get("doc_path", "")).removeprefix("profile_knowledge/").removesuffix(".md")
                    if item_id in seen_ids:
                        continue
                    item = active.get(item_id)
                    if item:
                        seen_ids.add(item_id)
                        results.append({
                            "id": item_id,
                            "title": item.get("title", "Note"),
                            "snippet": hit.get("snippet") or str(item.get("content", ""))[:260],
                            "score": hit.get("score", 0),
                        })
                self._send_json(200, {"query": query, "results": results})
                return
            if self.path == "/api/cron":
                with target_lock:
                    jobs = target_agent.cron_scheduler.list_jobs()
                self._send_json(200, {"jobs": jobs})
                return
            if self.path == "/api/usage":
                with target_lock:
                    summary = dict(target_agent.telemetry.summary())
                    tb = summary.get("tools_breakdown") or {}
                    summary["pages_viewed"] = sum(int(tb.get(k, 0)) for k in ("browse_url", "browser_open", "crawl_markdown", "web_search", "deep_research"))
                    summary["commands_run"] = sum(int(tb.get(k, 0)) for k in ("run_linux_command", "run_python_code", "process_start"))
                    summary["api_called"] = int(summary.get("llm_calls", 0))
                    ws_files = [
                        p for p in target_agent.config.workspace_dir.rglob("*")
                        if p.is_file() and p.name not in ("plan.json", "todo.md")
                    ] if target_agent.config.workspace_dir.exists() else []
                    summary["files_created"] = len(ws_files)
                    turn_ms = float(summary.get("total_turn_ms", 0.0))
                    eff_ms = turn_ms if turn_ms > 0 else float(summary.get("total_llm_ms", 0.0))
                    summary["time_worked_sec"] = round(eff_ms / 1000.0, 2)
                    summary["cache"] = (
                        target_agent.cache_hub.stats()
                        if hasattr(target_agent, "cache_hub")
                        else target_agent.llm_cache.stats()
                    )
                    if hasattr(target_agent, "telemetry"):
                        summary["failure_dashboard"] = target_agent.telemetry.failure_dashboard(limit=5)
                        summary["route_counts"] = dict(target_agent.telemetry.summary().get("route_counts", {}))
                self._send_json(200, summary)
                return
            if self.path == "/api/observability":
                with target_lock:
                    report = target_agent.telemetry.report(limit=10)
                    cache = target_agent.cache_hub.stats() if hasattr(target_agent, "cache_hub") else {}
                    audit = target_agent.audit_log.verify() if hasattr(target_agent, "audit_log") else {"ok": False}
                    dataset = target_agent.trajectory_store.dataset_stats() if hasattr(target_agent, "trajectory_store") else {}
                    si_status = target_agent.self_improver.status() if getattr(target_agent, "self_improver", None) is not None else {"enabled": False}
                self._send_json(200, {
                    "ok": True,
                    "telemetry": report,
                    "failure_dashboard": report.get("failure_dashboard", {}),
                    "lessons": report.get("lessons", []),
                    "cache": cache,
                    "audit": audit,
                    "dataset": dataset,
                    "self_improve": si_status,
                })
                return
            if self.path == "/api/security/audit":
                params = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                try:
                    limit = max(1, min(500, int((params.get("limit") or ["100"])[0])))
                except ValueError:
                    limit = 100
                with target_lock:
                    audit_log = target_agent.audit_log
                    entries = audit_log.read(limit=limit)
                    verification = audit_log.verify()
                self._send_json(200, {"ok": bool(verification.get("ok")), "entries": entries, "verification": verification})
                return
            if self.path == "/api/security/policy":
                with target_lock:
                    pol = target_agent.policy
                    info = {
                        "allowed_tools": sorted(pol.allowed_tools) if pol.allowed_tools is not None else None,
                        "denied_tools": sorted(pol.denied_tools),
                        "allowed_paths": sorted(pol.allowed_paths) if pol.allowed_paths is not None else None,
                        "denied_paths": sorted(pol.denied_paths),
                        "network_enabled": bool(pol.network_enabled),
                        "allowed_domains": sorted(pol.allowed_domains) if pol.allowed_domains is not None else None,
                        "denied_domains": sorted(pol.denied_domains),
                        "allowed_env_vars": sorted(pol.allowed_env_vars) if pol.allowed_env_vars is not None else None,
                        "denied_env_vars": sorted(pol.denied_env_vars),
                        "require_confirmation": bool(pol.require_confirmation),
                        "max_calls_per_turn": pol.max_calls_per_turn,
                    }
                self._send_json(200, {"ok": True, "policy": info})
                return
            if self.path == "/api/environment":
                backend = target_agent.execution_backend
                info_fn = getattr(backend, "environment_info", None)
                info = info_fn() if callable(info_fn) else {
                    "runtime": getattr(backend, "name", "unknown"),
                    "isolated_rootfs": False,
                    "memory_limit_bytes": None,
                    "workspace_quota_bytes": None,
                }
                self._send_json(200, {"session_id": target_agent.session_id, "environment": info})
                return
            if self.path == "/api/eval":
                from .evaluator import AgentEvaluator
                with target_lock:
                    sft_eval = AgentEvaluator.evaluate_sft_file(target_agent.trajectory_store.sft_path)
                    telem = target_agent.telemetry.summary()
                self._send_json(200, {"dataset": sft_eval, "telemetry": telem})
                return
            if self.path == "/api/traces":
                with target_lock:
                    events = target_agent.event_bus.get_events()
                self._send_json(200, {"events": events})
                return
            if self.path == "/api/plan":
                with target_lock:
                    plan = target_agent.planner.get_plan()
                self._send_json(200, plan)
                return
            if urllib.parse.urlparse(self.path).path == "/api/sessions":
                qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                q = str((qs.get("q") or [""])[0]).strip()
                with target_lock:
                    sess_list = target_agent.session_store.list_sessions(include_archived=True, query=q)
                self._send_json(200, {"sessions": sess_list, "current_session_id": target_agent.session_id, "query": q})
                return
            if urllib.parse.urlparse(self.path).path == "/api/sessions/resume":
                with target_lock:
                    resumable = target_agent.resumable_tasks()
                    current_sid = target_agent.session_id
                self._send_json(200, {
                    "ok": True,
                    "resumable": resumable,
                    "current_session_id": current_sid,
                })
                return
            if self.path == "/api/session/share":
                with target_lock:
                    share = target_agent.session_store.get_session_share(target_agent.session_id)
                self._send_json(200, {"ok": True, **share})
                return
            if self.path == "/api/session/collaborators":
                with target_lock:
                    collabs = target_agent.session_store.get_collaborators(target_agent.session_id)
                self._send_json(200, {"collaborators": collabs, "owner": "Owner"})
                return
            if self.path == "/api/connectors":
                with target_lock:
                    items = _load_connectors(target_agent.config.profile_dir)
                self._send_json(200, {"connectors": items})
                return
            if self.path == "/api/model":
                with target_lock:
                    cfg = target_agent.config
                    info = {
                        "provider": cfg.provider,
                        "model": cfg.model,
                        "base_url": cfg.base_url,
                        "enable_reflection": cfg.enable_reflection,
                        "enable_cache": cfg.enable_cache,
                    }
                self._send_json(200, info)
                return
            if self.path == "/api/session/meta":
                with target_lock:
                    meta = target_agent.session_store.get_session_meta(target_agent.session_id)
                self._send_json(200, meta)
                return
            if self.path == "/api/history":
                with target_lock:
                    presentations = target_agent.session_store.get_presentations(target_agent.session_id)
                    msgs = [
                        {**m.to_dict(), "ui": presentations.get(m.timestamp, {})}
                        for m in target_agent.conversation.get_messages()
                        if m.role in ("user", "assistant") and m.content and not m.tool_calls
                    ]
                    sid = target_agent.session_id
                self._send_json(200, {"session_id": sid, "messages": msgs})
                return
            if self.path == "/api/google/status":
                with target_lock:
                    st = target_agent.google_client.status()
                self._send_json(200, st)
                return
            if self.path == "/api/google/auth-url":
                try:
                    with target_lock:
                        url = target_agent.google_client.get_auth_url(state=resolved[0])
                    self._send_json(200, {"auth_url": url})
                except ValueError as exc:
                    self._send_json(400, {"error": str(exc)})
                return
            if self.path == "/api/account":
                if not user_id:
                    self._send_json(401, {"error": "Authenticated user account key required."})
                    return
                acct = tenant_manager.account_manager.get_account(user_id)
                self._send_json(200, acct or {"error": "Account not found"})
                return
            if urllib.parse.urlparse(self.path).path in ("/api/files/download", "/api/files/preview"):
                parsed = urllib.parse.urlparse(self.path)
                inline = parsed.path == "/api/files/preview"
                qs = urllib.parse.parse_qs(parsed.query)
                rel_name = (qs.get("name") or qs.get("path") or [""])[0].strip()
                if not rel_name:
                    self._send_json(400, {"error": "name query parameter is required"})
                    return
                with target_lock:
                    ws = target_agent.config.workspace_dir.resolve()
                    target_file = (ws / rel_name).resolve()
                    if not target_file.is_relative_to(ws):
                        self._send_json(403, {"error": "Access outside workspace is forbidden"})
                        return
                    if not target_file.is_file():
                        self._send_json(404, {"error": f"File not found: {rel_name}"})
                        return
                    data = target_file.read_bytes()
                    mime, _ = mimetypes.guess_type(target_file.name)
                if inline and mime not in ("image/png", "image/jpeg", "image/gif", "image/webp", "image/svg+xml", "image/avif", "image/bmp"):
                    self._send_json(415, {"error": "Inline preview is available for images only."})
                    return
                self.send_response(200)
                self.send_header("Content-Type", mime or "application/octet-stream")
                self.send_header("Content-Length", str(len(data)))
                disposition = "inline" if inline else "attachment"
                ascii_name = target_file.name.encode("ascii", "ignore").decode().replace('"', '').replace('\\', '').replace('\r', '').replace('\n', '') or "download"
                self.send_header("Content-Disposition", f'{disposition}; filename="{ascii_name}"; filename*=UTF-8\'\'{urllib.parse.quote(target_file.name)}')
                self.send_header("X-Content-Type-Options", "nosniff")
                if inline:
                    self.send_header("Content-Security-Policy", "sandbox; default-src 'none'; style-src 'unsafe-inline'")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                self.wfile.write(data)
                return

            if self.path == "/api/files":
                with target_lock:
                    ws = target_agent.config.workspace_dir.resolve()
                    files = [
                        {
                            "name": str(f.relative_to(ws)),
                            "path": str(f.relative_to(ws)),
                            "size": f.stat().st_size,
                            "download_url": f"/api/files/download?name={urllib.parse.quote(str(f.relative_to(ws)))}",
                        }
                        for f in sorted(ws.rglob("*"))
                        if f.is_file()
                    ]
                self._send_json(200, {"files": files})
                return

            self._send_json(404, {"error": f"Unknown endpoint: {self.path}"})

        def do_POST(self) -> None:
            if not self._origin_allowed():
                # Drain a bounded request body so the HTTP/1.1 connection stays
                # in sync; otherwise the unread body is parsed as a new request.
                try:
                    length = int(self.headers.get("Content-Length", "0") or "0")
                except ValueError:
                    length = 0
                if 0 < length <= 20 * 1024 * 1024:
                    try:
                        self.rfile.read(length)
                    except Exception:
                        pass
                else:
                    self.close_connection = True
                self._send_json(403, {"error": "Cross-origin request rejected."})
                return
            try:
                body = self._read_json()
            except Exception as exc:
                self._send_json(400, {"error": f"Invalid JSON: {exc}"})
                return
            if self.path == "/api/usage/rating":
                resolved = self._authorize_and_resolve()
                if resolved is None:
                    return
                target_agent, target_lock = resolved[1], resolved[2]
                try:
                    stars = int(body.get("stars"))
                    if stars < 1 or stars > 5:
                        raise ValueError
                except (TypeError, ValueError):
                    self._send_json(400, {"error": "stars must be an integer from 1 to 5"})
                    return
                with target_lock:
                    target_agent.telemetry.record_rating(stars)
                self._send_json(200, {"ok": True, "rating": stars})
                return
            if self.path.startswith("/api/apps/") and self.path.endswith("/collect"):
                segs = [s for s in self.path.split("/") if s]
                if len(segs) == 4 and segs[0] == "api" and segs[1] == "apps" and segs[3] == "collect":
                    client_ip = self.client_address[0] if self.client_address else "unknown"
                    allowed, retry_after = rate_limiter.allow(f"public_leads:{client_ip}")
                    if not allowed:
                        self._send_json(429, {"error": "Too many public form submissions."}, extra_headers={"Retry-After": str(retry_after)})
                        return
                    slug = segs[2]
                    resolved = self._authorize_and_resolve(enforce_rate_limit=False)
                    if resolved is None:
                        return
                    pub_agent, pub_lock = resolved[1], resolved[2]
                    try:
                        with pub_lock:
                            lead = pub_agent.webapp_host.collect_lead(
                                slug=slug,
                                data=body if isinstance(body, dict) else {},
                                source_path=str(body.get("source_path") or self.headers.get("Referer") or "/"),
                            )
                            pub_agent.fire_automation_event("lead_captured", {"slug": slug, **lead})
                        self._send_json(200, {"ok": True, "lead": lead})
                    except Exception as exc:
                        self._send_json(400, {"error": str(exc)})
                    return
            if self.path.startswith("/api/apps/") and self.path.endswith("/track"):
                segs = [s for s in self.path.split("/") if s]
                if len(segs) == 4 and segs[0] == "api" and segs[1] == "apps" and segs[3] == "track":
                    slug = segs[2]
                    resolved = self._authorize_and_resolve(enforce_rate_limit=False)
                    if resolved is None:
                        return
                    pub_agent, pub_lock = resolved[1], resolved[2]
                    try:
                        with pub_lock:
                            ev = pub_agent.webapp_host.record_event(
                                slug=slug,
                                event_type=str(body.get("event_type") or "custom"),
                                path=str(body.get("path") or "/"),
                                referrer=self.headers.get("Referer", ""),
                                user_agent=self.headers.get("User-Agent", ""),
                            )
                        self._send_json(200, {"ok": True, "event": ev})
                    except Exception as exc:
                        self._send_json(400, {"error": str(exc)})
                    return
            if self.path.startswith("/api/games/") and self.path.endswith("/scores"):
                segs = [s for s in self.path.split("/") if s]
                if len(segs) == 4 and segs[0] == "api" and segs[1] == "games" and segs[3] == "scores":
                    slug = segs[2]
                    resolved = self._authorize_and_resolve(enforce_rate_limit=False)
                    if resolved is None:
                        return
                    pub_agent, pub_lock = resolved[1], resolved[2]
                    try:
                        with pub_lock:
                            board = pub_agent.game_sandbox.submit_score(
                                slug=slug,
                                player=str(body.get("player") or "Player"),
                                score=int(body.get("score") or 0),
                            )
                        self._send_json(200, {"ok": True, "slug": slug, "scores": board})
                    except Exception as exc:
                        self._send_json(400, {"error": str(exc)})
                    return

            if self.path == "/api/auth/register":
                try:
                    # Public self-registration must never let callers choose a
                    # paid plan or arbitrary token quota.
                    acct = tenant_manager.account_manager.register(
                        email=str(body.get("email", "")),
                        password=str(body.get("password", "")),
                    )
                    self._send_json(201, self._auth_response_payload(acct), extra_headers={"Set-Cookie": self._auth_cookie(acct["api_key"], 2592000)})
                except ValueError as exc:
                    self._send_json(400, {"error": str(exc)})
                return

            if self.path == "/api/auth/login":
                try:
                    acct = tenant_manager.account_manager.login(
                        email=str(body.get("email", "")),
                        password=str(body.get("password", "")),
                    )
                    self._send_json(200, self._auth_response_payload(acct), extra_headers={"Set-Cookie": self._auth_cookie(acct["api_key"], 2592000)})
                except ValueError as exc:
                    self._send_json(401, {"error": str(exc)})
                return

            if self.path == "/api/auth/logout":
                auth_hdr = self.headers.get("Authorization", "")
                key_hdr = self.headers.get("X-API-Key", "")
                raw_tok = ""
                if auth_hdr.lower().startswith("bearer "):
                    raw_tok = auth_hdr[7:].strip()
                elif key_hdr.strip():
                    raw_tok = key_hdr.strip()
                else:
                    raw_tok = self._extract_cookie_token()
                if raw_tok:
                    tenant_manager.account_manager.revoke_api_key(raw_tok)
                self._send_json(
                    200,
                    {"ok": True, "logged_out": True},
                    extra_headers={"Set-Cookie": self._auth_cookie("", 0)},
                )
                return

            # session_id in request bodies identifies a conversation, not a tenant.
            explicit_session = str(body.get("user") or "").strip()
            resolved = self._authorize_and_resolve(explicit_session=explicit_session)
            if resolved is None:
                return
            tenant_id, target_agent, target_lock, user_id = resolved

            if self.path == "/api/templates":
                try:
                    mgr = TaskTemplatesManager(target_agent.config.data_dir)
                    rec = mgr.create_template(
                        title_en=str(body.get("title_en") or body.get("title") or ""),
                        prompt_en=str(body.get("prompt_en") or body.get("prompt") or ""),
                        title_ar=str(body.get("title_ar") or ""),
                        prompt_ar=str(body.get("prompt_ar") or ""),
                        category=str(body.get("category") or "Custom"),
                        icon=str(body.get("icon") or "✨"),
                        desc_en=str(body.get("desc_en") or ""),
                        desc_ar=str(body.get("desc_ar") or ""),
                    )
                    self._send_json(201, {"ok": True, "template": rec})
                except Exception as exc:
                    self._send_json(400, {"error": _safe_err(exc)})
                return

            if self.path == "/api/sandboxes":
                action = str(body.get("action") or "provision").strip().lower()
                try:
                    if action == "provision":
                        res = cloud_sandbox.provision(tenant_id, target_agent.config.workspace_dir)
                    elif action == "exec":
                        cmd = str(body.get("command") or "").strip()
                        if not cmd:
                            self._send_json(400, {"error": "command is required for exec"})
                            return
                        res = cloud_sandbox.execute(tenant_id, target_agent.config.workspace_dir, cmd)
                    elif action == "reset":
                        res = cloud_sandbox.reset(tenant_id, target_agent.config.workspace_dir)
                    elif action == "destroy":
                        res = cloud_sandbox.destroy(tenant_id)
                    elif action == "cleanup":
                        res = cloud_sandbox.cleanup_expired()
                    else:
                        self._send_json(400, {"error": f"Unknown sandbox action: {action}"})
                        return
                    self._send_json(200 if res.get("ok", True) else 400, res)
                except Exception as exc:
                    self._send_json(400, {"error": _safe_err(exc)})
                return

            if self.path == "/api/system/backup":
                try:
                    from datetime import datetime, timezone
                    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
                    dest_zip = (target_agent.config.data_dir / "backups" / f"ethos_backup_{stamp}.zip").resolve()
                    res = storage_db.create_backup(target_agent.config.data_dir, dest_zip)
                    self._send_json(200, res)
                except Exception as exc:
                    self._send_json(500, {"error": _safe_err(exc)})
                return

            if self.path == "/api/google/token":
                acc_tok = str(body.get("access_token", "")).strip()
                if not acc_tok:
                    self._send_json(400, {"error": "access_token is required"})
                    return
                with target_lock:
                    st = target_agent.google_client.set_tokens(
                        access_token=acc_tok,
                        refresh_token=str(body.get("refresh_token", "")),
                        expires_in=int(body.get("expires_in", 3600)),
                    )
                self._send_json(200, st)
                return

            if self.path == "/api/google/disconnect":
                with target_lock:
                    st = target_agent.google_client.disconnect()
                self._send_json(200, st)
                return

            if self.path == "/api/sessions/continue":
                note = str(body.get("note", ""))
                target_agent.resolve_human_takeover(note=note)
                self._send_json(200, {"continued": True, "note": note})
                return
            if self.path == "/api/sessions/resume":
                with target_lock:
                    ok = target_agent.resume_latest_checkpoint()
                    sid = target_agent.session_id
                    plan = target_agent.planner.get_plan()
                    resumable = target_agent.resumable_tasks()
                current_entry = next(
                    (item for item in resumable if str(item.get("session_id") or "") == str(sid or "")),
                    {},
                )
                self._send_json(200, {
                    "resumed": ok,
                    "session_id": sid,
                    "plan": plan,
                    "resumable": resumable,
                    "has_plan": bool(isinstance(plan, dict) and plan.get("steps")),
                    "remaining_steps": int(current_entry.get("remaining_steps") or 0),
                    "saved_at": current_entry.get("saved_at", ""),
                })
                return
            if self.path == "/api/session/meta":
                with target_lock:
                    meta = target_agent.session_store.update_session_meta(
                        target_agent.session_id,
                        title=body.get("title"),
                        pinned=body.get("pinned"),
                        starred=body.get("starred"),
                        archived=body.get("archived"),
                        project_name=body.get("project_name"),
                    )
                self._send_json(200, meta)
                return
            if self.path == "/api/session/share":
                mode = str(body.get("mode") or "only_me").strip().lower()
                if mode not in ("only_me", "public"):
                    self._send_json(400, {"error": "mode must be 'only_me' or 'public'"})
                    return
                with target_lock:
                    share = target_agent.session_store.set_session_share(target_agent.session_id, mode)
                if share.get("ok") is False:
                    self._send_json(404, {"error": share.get("error") or "Conversation not found"})
                    return
                self._send_json(200, share)
                return
            if self.path == "/api/session/collaborators":
                email = str(body.get("email", "")).strip()
                role = str(body.get("role", "Editor")).strip()
                if not email:
                    self._send_json(400, {"error": "email is required"})
                    return
                with target_lock:
                    collabs = target_agent.session_store.add_collaborator(target_agent.session_id, email=email, role=role)
                self._send_json(200, {"collaborators": collabs})
                return
            if self.path == "/api/models/discover":
                provider = str(body.get("provider") or "auto").strip().lower()
                raw_base = str(body.get("base_url") or "").strip().rstrip("/")
                api_key = str(body.get("api_key") or "").strip()
                for endpoint_suffix in ("/chat/completions", "/responses", "/models"):
                    if raw_base.lower().endswith(endpoint_suffix):
                        raw_base = raw_base[:-len(endpoint_suffix)].rstrip("/")
                        break
                if provider == "auto":
                    host = (urllib.parse.urlparse(raw_base).hostname or "").lower()
                    provider = "gemini" if "generativelanguage.googleapis.com" in host else ("ollama" if "localhost:11434" in raw_base or "127.0.0.1:11434" in raw_base else "openai")
                if provider not in {"openai", "gemini", "litellm", "ollama"}:
                    self._send_json(400, {"error": "Unsupported model provider."})
                    return
                if not raw_base:
                    if provider == "gemini":
                        raw_base = "https://generativelanguage.googleapis.com/v1beta"
                    elif provider == "ollama":
                        raw_base = "http://localhost:11434/v1"
                    else:
                        raw_base = "https://api.openai.com/v1"
                parsed = urllib.parse.urlparse(raw_base)
                if parsed.scheme not in ("http", "https") or not parsed.netloc:
                    self._send_json(400, {"error": "Invalid base_url: http:// or https:// URL required."})
                    return
                url_error = _model_discovery_url_error(raw_base, provider)
                if url_error:
                    self._send_json(400, {"error": url_error})
                    return
                host_only = (parsed.hostname or "").lower()
                if host_only == "jarvisai.to" or host_only.endswith(".jarvisai.to"):
                    if not api_key:
                        self._send_json(400, {"error": "Enter your Jarvis API key to verify the connection."})
                        return
                    target_url = f"{raw_base}/models"
                    headers = {
                        "Accept": "application/json",
                        "Authorization": f"Bearer {api_key}",
                        "X-OpenAI-Actor-Authorization": "local-image-extension",
                        "User-Agent": "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36",
                    }
                    req = urllib.request.Request(target_url, headers=headers, method="GET")
                    opener = urllib.request.build_opener(_NoRedirect())
                    try:
                        with opener.open(req, timeout=15) as resp:
                            payload = json.loads(resp.read().decode("utf-8", errors="replace"))
                    except urllib.error.HTTPError as exc:
                        details = exc.read().decode("utf-8", errors="replace")
                        if exc.code == 401:
                            message = "Jarvis rejected this API key (401). Replace it with an active API key from your Jarvis account."
                        elif exc.code == 403:
                            message = "Jarvis denied model discovery (403) even with its required actor authorization header. Verify the key type and account permissions in Jarvis."
                        else:
                            message = f"Jarvis model discovery failed (HTTP {exc.code}): {_safe_err(RuntimeError(details))}"
                        self._send_json(400, {"error": message})
                        return
                    models = []
                    if isinstance(payload, dict):
                        entries = payload.get("data") if isinstance(payload.get("data"), list) else payload.get("models", [])
                        for entry in entries:
                            if isinstance(entry, dict):
                                name = entry.get("id") or entry.get("name")
                                if name:
                                    models.append(str(name))
                            elif isinstance(entry, str) and entry.strip():
                                models.append(entry.strip())
                    models = list(dict.fromkeys(models))
                    if not models:
                        self._send_json(400, {"error": "Jarvis accepted the request but returned no models available to this key."})
                        return
                    model = models[0]
                    self._send_json(200, {
                        "ok": True,
                        "provider": "openai",
                        "api_mode": "responses",
                        "base_url": raw_base,
                        "models": models,
                        "selected_model": model,
                        "count": len(models),
                        "verified": True,
                        "message": f"Jarvis authenticated this key and returned {len(models)} available model(s). Selected {model}.",
                    })
                    return
                try:
                    hdrs = {"Accept": "application/json"}
                    if provider == "gemini" or "generativelanguage.googleapis.com" in host_only:
                        sep = "&" if "?" in raw_base else "?"
                        target_url = f"{raw_base}/models{sep}key={urllib.parse.quote(api_key)}" if api_key else f"{raw_base}/models"
                    elif provider == "ollama" and not raw_base.endswith("/v1"):
                        target_url = f"{raw_base}/api/tags"
                    elif raw_base.endswith(("/v1", "/v1beta", "/v2")):
                        target_url = f"{raw_base}/models"
                    else:
                        target_url = f"{raw_base}/v1/models"
                    if api_key and provider != "gemini":
                        hdrs["Authorization"] = f"Bearer {api_key}"
                    req = urllib.request.Request(target_url, headers=hdrs, method="GET")
                    opener = urllib.request.build_opener(_NoRedirect())
                    try:
                        with opener.open(req, timeout=10) as resp:
                            payload = json.loads(resp.read().decode("utf-8", errors="replace"))
                    except urllib.error.HTTPError as exc:
                        if exc.code in (401, 403, 404, 405):
                            reason = {
                                401: "The provider rejected the API key while listing models. Enter or verify the key; you can still type a model ID manually.",
                                403: "The provider blocks model listing for this key/account. This does not prove the chat API is unsupported; type the model ID manually and the API mode will be detected on the first message.",
                                404: "The models endpoint is unavailable. Type the model ID manually; chat API compatibility will be detected on the first message.",
                                405: "The provider does not allow model listing with GET. Type the model ID manually; chat API compatibility will be detected on the first message.",
                            }[exc.code]
                            self._send_json(200, {"ok": True, "provider": provider, "base_url": raw_base, "models": [], "count": 0, "model_list_unavailable": True, "status_code": exc.code, "message": reason})
                            return
                        raise
                    models = []
                    if isinstance(payload, dict):
                        if isinstance(payload.get("data"), list):
                            models = [str(m.get("id") or m.get("name")) for m in payload["data"] if isinstance(m, dict) and (m.get("id") or m.get("name"))]
                        elif isinstance(payload.get("models"), list):
                            for m in payload["models"]:
                                if isinstance(m, dict):
                                    mid = str(m.get("id") or m.get("name") or "")
                                    if mid.startswith("models/"):
                                        mid = mid[len("models/"):]
                                    if mid:
                                        models.append(mid)
                                elif isinstance(m, str):
                                    models.append(m)
                    models = list(dict.fromkeys(models))
                    self._send_json(200, {"ok": True, "provider": provider, "base_url": raw_base, "models": models, "count": len(models)})
                except Exception as exc:
                    self._send_json(400, {"error": f"Failed to load models: {_safe_err(exc)}"})
                return

            if self.path == "/api/model":
                with target_lock:
                    cfg = target_agent.config
                    if body.get("provider"):
                        cfg.provider = str(body["provider"]).strip().lower()
                    if body.get("model"):
                        cfg.model = str(body["model"]).strip()
                    if "api_key" in body:
                        cfg.api_key = str(body.get("api_key") or "").strip()
                    if "base_url" in body:
                        cfg.base_url = str(body.get("base_url") or "").strip()
                    if "api_mode" in body:
                        cfg.api_mode = str(body.get("api_mode") or "auto").strip().lower()
                        if cfg.api_mode not in {"auto", "chat_completions", "responses"}:
                            cfg.api_mode = "auto"
                    if "jarvisai.to" in cfg.base_url.lower() and cfg.api_mode == "auto":
                        cfg.api_mode = "responses"
                    if "enable_reflection" in body:
                        cfg.enable_reflection = bool(body["enable_reflection"])
                    if "enable_cache" in body:
                        cfg.enable_cache = bool(body["enable_cache"])
                    if cfg.provider != "mock" and body.get("reinit_llm", True):
                        try:
                            from .llm import create_llm_provider
                            target_agent.llm = create_llm_provider(cfg)
                            target_agent.refresh_fallback_candidates()
                        except Exception as exc:
                            self._send_json(400, {"error": str(exc)})
                            return
                    out = {"provider": cfg.provider, "model": cfg.model, "base_url": cfg.base_url, "api_mode": cfg.api_mode, "enable_reflection": cfg.enable_reflection, "enable_cache": cfg.enable_cache}
                self._send_json(200, out)
                return
            if self.path == "/api/design-import":
                src_val = body.get("source")
                if isinstance(src_val, dict):
                    src_str = json.dumps(src_val, ensure_ascii=False)
                else:
                    src_str = str(src_val or "")
                try:
                    with target_lock:
                        res = target_agent.design_importer.import_to_workspace(
                            source=src_str,
                            output_slug=str(body.get("output_slug") or "imported-ui"),
                            title=str(body.get("title") or ""),
                            publish_webapp=bool(body.get("publish_webapp", False)),
                        )
                    self._send_json(200, {"ok": True, **res})
                except Exception as exc:
                    self._send_json(400, {"error": str(exc)})
                return
            if self.path == "/api/admin/billing":
                action = str(body.get("action") or "get").strip().lower()
                aid = str(body.get("account_id") or body.get("user_id") or "default").strip() or "default"
                plan = str(body.get("plan") or "free").strip().lower()
                account_manager = tenant_manager.account_manager
                is_local = aid in ("default", "local")
                real_acct = None if is_local else account_manager.find_account(aid)
                try:
                    if action == "set_plan":
                        if is_local:
                            with target_lock:
                                res = target_agent.billing_portal.set_plan("default", plan)
                            self._send_json(200, {"ok": True, "billing": res, "scope": "local"})
                            return
                        if not real_acct:
                            self._send_json(404, {
                                "error": "Account not found. Use a registered user_id/email or 'default' for the local portal.",
                            })
                            return
                        with target_lock:
                            res = target_agent.billing_portal.set_plan(real_acct["user_id"], plan)
                        updated = account_manager.update_plan(real_acct["user_id"], plan)
                        self._send_json(200, {
                            "ok": True,
                            "billing": res,
                            "account": updated,
                            "scope": "account",
                        })
                        return
                    if action == "record_usage":
                        tokens = int(body.get("tokens") or 0)
                        cost = float(body.get("cost_usd") or 0.0)
                        if real_acct:
                            account_manager.record_usage(real_acct["user_id"], tokens)
                            with target_lock:
                                res = target_agent.billing_portal.record_usage(real_acct["user_id"], tokens, cost)
                            self._send_json(200, {
                                "ok": True,
                                "billing": res,
                                "account": account_manager.get_account(real_acct["user_id"]),
                                "scope": "account",
                            })
                            return
                        if not is_local:
                            self._send_json(404, {"error": "Account not found."})
                            return
                        with target_lock:
                            res = target_agent.billing_portal.record_usage("default", tokens, cost)
                        self._send_json(200, {"ok": True, "billing": res, "scope": "local"})
                        return
                    if action == "check_quota":
                        if real_acct:
                            allowed, remaining = account_manager.check_quota(real_acct["user_id"])
                            self._send_json(200, {
                                "ok": True,
                                "scope": "account",
                                "account_id": real_acct["user_id"],
                                "plan": real_acct["plan"],
                                "allowed": allowed,
                                "remaining_tokens": remaining,
                                "reason": "" if allowed else "Token quota exceeded.",
                            })
                            return
                        if not is_local:
                            self._send_json(404, {"error": "Account not found."})
                            return
                        with target_lock:
                            res = target_agent.billing_portal.check_quota("default")
                        self._send_json(200, {"ok": True, "scope": "local", **res})
                        return
                    if real_acct:
                        with target_lock:
                            res = target_agent.billing_portal.get_account_billing(real_acct["user_id"])
                        self._send_json(200, {
                            "ok": True,
                            "billing": res,
                            "account": real_acct,
                            "scope": "account",
                        })
                        return
                    if not is_local:
                        self._send_json(404, {"error": "Account not found."})
                        return
                    with target_lock:
                        res = target_agent.billing_portal.get_account_billing("default")
                    self._send_json(200, {"ok": True, "billing": res, "scope": "local"})
                except ValueError as exc:
                    self._send_json(400, {"error": str(exc)})
                except Exception as exc:
                    self._send_json(400, {"error": str(exc)})
                return
            if self.path == "/api/mobile-apps":
                action = str(body.get("action") or "create").strip().lower()
                slug = str(body.get("slug") or "").strip()
                try:
                    with target_lock:
                        if action == "delete":
                            ok = target_agent.mobile_builder.delete_app(slug)
                            self._send_json(200 if ok else 404, {"ok": ok})
                            return
                        if action == "export_zip":
                            res = target_agent.mobile_builder.export_zip(slug)
                            self._send_json(200, {"ok": True, **res})
                            return
                        app = target_agent.mobile_builder.create_app(
                            slug=slug,
                            title=str(body.get("title") or slug),
                            framework=str(body.get("framework") or "pwa"),
                            screens=body.get("screens") or ["Home", "Explore", "Profile"],
                            publish_pwa=bool(body.get("publish_pwa", True)),
                        )
                    self._send_json(200, {"ok": True, "mobile_app": app})
                except Exception as exc:
                    self._send_json(400, {"error": str(exc)})
                return
            if self.path == "/api/hub/connectors":
                action = str(body.get("action") or "register_connector").strip().lower()
                if action in ("register_mcp", "delete_mcp", "discover_mcp") and not self._is_admin_request():
                    self._send_json(403, {"error": "Admin access required for MCP server management."})
                    return
                try:
                    with target_lock:
                        if action == "toggle_connector":
                            c = target_agent.connectors_hub.set_connector_enabled(
                                str(body.get("connector_id") or ""),
                                bool(body.get("enabled", True)),
                            )
                            self._send_json(200, {"ok": True, "connector": c})
                            return
                        if action == "delete_connector":
                            ok = target_agent.connectors_hub.delete_connector(str(body.get("connector_id") or ""))
                            self._send_json(200 if ok else 404, {"ok": ok})
                            return
                        if action == "trigger_zapier":
                            res = target_agent.connectors_hub.trigger_zapier(
                                str(body.get("connector_id") or ""),
                                payload=body.get("payload") or {},
                            )
                            self._send_json(200, res)
                            return
                        if action == "register_mcp":
                            srv = target_agent.connectors_hub.register_mcp_server(
                                name=str(body.get("name") or "MCP Server"),
                                transport=str(body.get("transport") or "stdio"),
                                command=body.get("command") or [],
                                url=str(body.get("url") or ""),
                            )
                            self._send_json(200, {"ok": True, "server": srv})
                            return
                        if action == "delete_mcp":
                            ok = target_agent.connectors_hub.delete_mcp_server(str(body.get("server_id") or ""))
                            self._send_json(200 if ok else 404, {"ok": ok})
                            return
                        if action == "discover_mcp":
                            res = target_agent.connectors_hub.discover_mcp_tools(str(body.get("server_id") or ""))
                            self._send_json(200, {"ok": True, **res})
                            return
                        c = target_agent.connectors_hub.register_connector(
                            provider=str(body.get("provider") or "zapier"),
                            name=str(body.get("name") or ""),
                            endpoint_url=str(body.get("endpoint_url") or ""),
                            api_key=str(body.get("api_key") or ""),
                        )
                    self._send_json(200, {"ok": True, "connector": c})
                except Exception as exc:
                    self._send_json(400, {"error": str(exc)})
                return
            if self.path == "/api/browser-ext/sync":
                with target_lock:
                    sess = target_agent.browser_ext_bridge.sync_state(
                        ext_id=str(body.get("ext_id") or "default_ext"),
                        browser_name=str(body.get("browser_name") or "Chromium"),
                        active_url=str(body.get("active_url") or ""),
                        active_title=str(body.get("active_title") or ""),
                        dom_preview=str(body.get("dom_preview") or ""),
                        tabs=body.get("tabs"),
                    )
                self._send_json(200, {"ok": True, "session": sess})
                return
            if self.path == "/api/browser-ext/action":
                try:
                    with target_lock:
                        act = target_agent.browser_ext_bridge.enqueue_action(
                            ext_id=str(body.get("ext_id") or "").strip(),
                            action=str(body.get("action") or "extract_dom"),
                            payload=body.get("payload") or {},
                        )
                    self._send_json(200, {"ok": True, "action": act})
                except Exception as exc:
                    self._send_json(400, {"error": str(exc)})
                return
            if self.path == "/api/browser-ext/result":
                with target_lock:
                    res = target_agent.browser_ext_bridge.submit_result(
                        action_id=str(body.get("action_id") or "").strip(),
                        status=str(body.get("status") or "completed"),
                        result=str(body.get("result") or ""),
                    )
                if res is None:
                    self._send_json(404, {"error": "Action not found"})
                    return
                self._send_json(200, {"ok": True, "action": res})
                return
            if self.path == "/api/desktop/pair":
                with target_lock:
                    tok = target_agent.desktop_daemon.create_pairing_token(label=str(body.get("label") or "My Computer"))
                self._send_json(200, {"ok": True, **tok})
                return
            if self.path == "/api/desktop/register":
                with target_lock:
                    node = target_agent.desktop_daemon.register_node(
                        node_id=str(body.get("node_id") or ""),
                        hostname=str(body.get("hostname") or ""),
                        os_name=str(body.get("os_name") or ""),
                        label=str(body.get("label") or "My Computer"),
                        cpu_load=float(body.get("cpu_load") or 0.0),
                        ram_free_mb=int(body.get("ram_free_mb") or 0),
                        disk_free_gb=float(body.get("disk_free_gb") or 0.0),
                        capabilities=body.get("capabilities"),
                        pairing_token=str(body.get("pairing_token") or ""),
                    )
                self._send_json(200, {"ok": True, "node": node})
                return
            if self.path == "/api/desktop/command":
                try:
                    with target_lock:
                        cmd = target_agent.desktop_daemon.enqueue_command(
                            node_id=str(body.get("node_id") or "").strip(),
                            action=str(body.get("action") or "sysinfo"),
                            payload=body.get("payload") or {},
                        )
                    self._send_json(200, {"ok": True, "command": cmd})
                except Exception as exc:
                    self._send_json(400, {"error": str(exc)})
                return
            if self.path == "/api/desktop/result":
                with target_lock:
                    res = target_agent.desktop_daemon.submit_result(
                        cmd_id=str(body.get("cmd_id") or "").strip(),
                        status=str(body.get("status") or "completed"),
                        output=str(body.get("output") or ""),
                    )
                if res is None:
                    self._send_json(404, {"error": "Command not found"})
                    return
                self._send_json(200, {"ok": True, "command": res})
                return
            if self.path == "/api/games":
                action = str(body.get("action") or "create").strip().lower()
                slug = str(body.get("slug") or "").strip()
                try:
                    with target_lock:
                        if action == "update":
                            res = target_agent.game_sandbox.update_game_files(slug, body.get("files") or {})
                            self._send_json(200, {"ok": True, **res})
                            return
                        if action == "delete":
                            ok = target_agent.game_sandbox.delete_game(slug)
                            self._send_json(200 if ok else 404, {"ok": ok})
                            return
                        g = target_agent.game_sandbox.create_game(
                            slug=slug,
                            title=str(body.get("title") or slug),
                            genre=str(body.get("genre") or "arcade_dodger"),
                            custom_html=str(body.get("custom_html") or ""),
                        )
                    self._send_json(200, {"ok": True, "game": g})
                except Exception as exc:
                    self._send_json(400, {"error": str(exc)})
                return
            if self.path.startswith("/api/games/") and self.path.endswith("/scores"):
                segs = [s for s in self.path.split("/") if s]
                if len(segs) == 4 and segs[0] == "api" and segs[1] == "games" and segs[3] == "scores":
                    slug = segs[2]
                    try:
                        with target_lock:
                            board = target_agent.game_sandbox.submit_score(
                                slug=slug,
                                player=str(body.get("player") or "Player"),
                                score=int(body.get("score") or 0),
                            )
                        self._send_json(200, {"ok": True, "slug": slug, "scores": board})
                    except Exception as exc:
                        self._send_json(400, {"error": str(exc)})
                    return
            if self.path == "/api/video-timelines":
                action = str(body.get("action") or "create").strip().lower()
                tid = str(body.get("timeline_id") or "").strip()
                try:
                    with target_lock:
                        if action == "add_clip":
                            res = target_agent.video_timeline.add_clip(
                                timeline_id=tid,
                                clip_type=str(body.get("clip_type") or "color"),
                                source=str(body.get("source") or ""),
                                duration=float(body.get("duration") or 3.0),
                                color=str(body.get("color") or "#0f172a"),
                                caption=str(body.get("caption") or ""),
                            )
                            if res is None:
                                self._send_json(404, {"error": "Timeline not found"})
                                return
                            self._send_json(200, {"ok": True, "clip": res})
                            return
                        if action == "add_audio":
                            res = target_agent.video_timeline.add_audio_track(
                                timeline_id=tid,
                                source=str(body.get("source") or ""),
                                tts_text=str(body.get("tts_text") or ""),
                                start_sec=float(body.get("start_sec") or 0.0),
                                volume=float(body.get("volume") or 1.0),
                            )
                            if res is None:
                                self._send_json(404, {"error": "Timeline not found"})
                                return
                            self._send_json(200, {"ok": True, "track": res})
                            return
                        if action == "add_subtitle":
                            res = target_agent.video_timeline.add_subtitle(
                                timeline_id=tid,
                                text=str(body.get("text") or ""),
                                start_sec=float(body.get("start_sec") or 0.0),
                                end_sec=float(body.get("end_sec") or 3.0),
                            )
                            if res is None:
                                self._send_json(404, {"error": "Timeline not found"})
                                return
                            self._send_json(200, {"ok": True, "subtitle": res})
                            return
                        if action == "render":
                            res = target_agent.video_timeline.render_timeline(
                                timeline_id=tid,
                                output_filename=str(body.get("output_filename") or ""),
                            )
                            self._send_json(200, {"ok": True, "render": res})
                            return
                        if action == "delete":
                            ok = target_agent.video_timeline.delete_timeline(tid)
                            self._send_json(200 if ok else 404, {"ok": ok})
                            return
                        tl = target_agent.video_timeline.create_timeline(
                            name=str(body.get("name") or "Untitled Video"),
                            width=int(body.get("width") or 1280),
                            height=int(body.get("height") or 720),
                            fps=int(body.get("fps") or 30),
                        )
                    self._send_json(200, {"ok": True, "timeline": tl})
                except Exception as exc:
                    self._send_json(400, {"error": str(exc)})
                return
            if self.path == "/api/canvas":
                action = str(body.get("action") or "create").strip().lower()
                cid = str(body.get("canvas_id") or "").strip()
                try:
                    with target_lock:
                        if action in ("add_element", "update_element"):
                            el = target_agent.design_canvas.upsert_element(cid, body.get("element") or {})
                            if el is None:
                                self._send_json(404, {"error": "Canvas not found"})
                                return
                            self._send_json(200, {"ok": True, "element": el})
                            return
                        if action == "delete_element":
                            ok = target_agent.design_canvas.delete_element(cid, str(body.get("element_id") or ""))
                            self._send_json(200 if ok else 404, {"ok": ok})
                            return
                        if action == "export":
                            exp = target_agent.design_canvas.export_canvas(
                                cid,
                                filename=str(body.get("filename") or ""),
                                fmt=str(body.get("fmt") or "svg"),
                            )
                            self._send_json(200, {"ok": True, "export": exp})
                            return
                        if action == "delete":
                            ok = target_agent.design_canvas.delete_canvas(cid)
                            self._send_json(200 if ok else 404, {"ok": ok})
                            return
                        c = target_agent.design_canvas.create_canvas(
                            name=str(body.get("name") or "Untitled Design"),
                            width=int(body.get("width") or 1200),
                            height=int(body.get("height") or 800),
                            background=str(body.get("background") or "#0f172a"),
                        )
                    self._send_json(200, {"ok": True, "canvas": c})
                except Exception as exc:
                    self._send_json(400, {"error": str(exc)})
                return
            if self.path == "/api/previews":
                try:
                    if body.get("action") == "stop":
                        result = target_agent.public_previews.stop(str(body.get("preview_id", "")))
                    else:
                        with target_lock:
                            result = target_agent.public_previews.start(str(body.get("source_dir", "")), int(body.get("duration_minutes", 60)))
                    self._send_json(200, result)
                except Exception as exc:
                    self._send_json(400, {"error": str(exc)})
                return
            if self.path == "/api/apps":
                action = str(body.get("action") or "publish").strip().lower()
                slug = str(body.get("slug") or "").strip()
                try:
                    with target_lock:
                        if action == "unpublish":
                            res = target_agent.webapp_host.set_published(slug, False)
                            if res is None:
                                self._send_json(404, {"error": "App not found"})
                                return
                            self._send_json(200, {"ok": True, "app": res})
                            return
                        if action == "delete":
                            ok = target_agent.webapp_host.delete_app(slug)
                            self._send_json(200 if ok else 404, {"ok": ok})
                            return
                        res = target_agent.webapp_host.publish_app(
                            slug=slug,
                            title=str(body.get("title") or slug),
                            files=body.get("files") if isinstance(body.get("files"), dict) else (
                                {"index.html": str(body["html_content"])} if body.get("html_content") else None
                            ),
                            source_dir=str(body.get("source_dir") or ""),
                        )
                    try:
                        res["verification"] = verify_hosted_site(target_agent.webapp_host, res.get("slug") or slug)
                    except Exception as exc:
                        res["verification"] = {
                            "ok": False,
                            "error": "verifier_error",
                            "errors": [{"code": "verifier_error", "path": slug, "message": _safe_err(exc)}],
                        }
                    self._send_json(200, {"ok": True, "app": res})
                except Exception as exc:
                    self._send_json(400, {"error": str(exc)})
                return
            if self.path.startswith("/api/apps/") and self.path.endswith("/collect"):
                segs = [s for s in self.path.split("/") if s]
                if len(segs) == 4 and segs[0] == "api" and segs[1] == "apps" and segs[3] == "collect":
                    slug = segs[2]
                    try:
                        with target_lock:
                            lead = target_agent.webapp_host.collect_lead(
                                slug=slug,
                                data=body if isinstance(body, dict) else {},
                                source_path=str(body.get("source_path") or self.headers.get("Referer") or "/"),
                            )
                            target_agent.fire_automation_event("lead_captured", {"slug": slug, **lead})
                        self._send_json(200, {"ok": True, "lead": lead})
                    except Exception as exc:
                        self._send_json(400, {"error": str(exc)})
                    return
            if self.path.startswith("/api/apps/") and self.path.endswith("/track"):
                segs = [s for s in self.path.split("/") if s]
                if len(segs) == 4 and segs[0] == "api" and segs[1] == "apps" and segs[3] == "track":
                    slug = segs[2]
                    try:
                        with target_lock:
                            ev = target_agent.webapp_host.record_event(
                                slug=slug,
                                event_type=str(body.get("event_type") or "custom"),
                                path=str(body.get("path") or "/"),
                                referrer=self.headers.get("Referer", ""),
                                user_agent=self.headers.get("User-Agent", ""),
                            )
                        self._send_json(200, {"ok": True, "event": ev})
                    except Exception as exc:
                        self._send_json(400, {"error": str(exc)})
                    return
            if self.path.startswith("/api/apps/") and self.path.endswith("/db"):
                segs = [s for s in self.path.split("/") if s]
                if len(segs) == 4 and segs[0] == "api" and segs[1] == "apps" and segs[3] == "db":
                    slug = segs[2]
                    action = str(body.get("action") or "insert").strip().lower()
                    try:
                        with target_lock:
                            if action == "exec":
                                res = target_agent.webapp_host.db_exec(
                                    slug=slug,
                                    sql=str(body.get("sql") or ""),
                                    params=body.get("params") or [],
                                )
                            elif action == "query":
                                res = target_agent.webapp_host.db_query(
                                    slug=slug,
                                    table=str(body.get("table") or "app_kv"),
                                    limit=int(body.get("limit") or 100),
                                )
                            else:
                                res = target_agent.webapp_host.db_insert(
                                    slug=slug,
                                    table=str(body.get("table") or "entries"),
                                    record=body.get("record") or {},
                                )
                        self._send_json(200, {"ok": True, **res})
                    except Exception as exc:
                        self._send_json(400, {"error": str(exc)})
                    return
            if self.path.startswith("/api/automations/webhook/"):
                ev_type = self.path[len("/api/automations/webhook/"):].strip("/")
                if not ev_type:
                    self._send_json(400, {"error": "event_type is required"})
                    return
                with target_lock:
                    triggered = target_agent.fire_automation_event(ev_type, body if isinstance(body, dict) else {})
                self._send_json(200, {"ok": True, "event_type": ev_type, "triggered_count": len(triggered), "triggered": triggered})
                return
            if self.path == "/api/automations":
                action = str(body.get("action") or "create").strip().lower()
                with target_lock:
                    if action == "toggle":
                        rid = str(body.get("rule_id") or "").strip()
                        en = bool(body.get("enabled", True))
                        res = target_agent.automation_engine.toggle_rule(rid, en)
                        if res is None:
                            self._send_json(404, {"error": f"Rule '{rid}' not found"})
                            return
                        self._send_json(200, {"ok": True, "rule": res})
                        return
                    if action == "delete":
                        rid = str(body.get("rule_id") or "").strip()
                        ok = target_agent.automation_engine.delete_rule(rid)
                        self._send_json(200 if ok else 404, {"ok": ok})
                        return
                    if action == "trigger":
                        ev_type = str(body.get("event_type") or "custom").strip()
                        payload = body.get("payload") or {}
                        triggered = target_agent.fire_automation_event(ev_type, payload)
                        self._send_json(200, {"ok": True, "event_type": ev_type, "triggered_count": len(triggered), "triggered": triggered})
                        return
                    rule = target_agent.automation_engine.add_rule(
                        name=str(body.get("name") or "Automation"),
                        event_type=str(body.get("event_type") or "webhook"),
                        prompt_template=str(body.get("prompt_template") or "Handle {event_type}: {payload}"),
                        filter_contains=str(body.get("filter_contains") or ""),
                    )
                self._send_json(200, {"ok": True, "rule": rule})
                return
            if self.path == "/api/cascade/preview":
                q = str(body.get("query") or "").strip()
                max_sk = int(body.get("max_skills") or 2)
                max_ch = int(body.get("max_chars") or 2400)
                with target_lock:
                    pstate = _profile_state_for(target_agent, user_id)
                    s_states = pstate.get("skill_states", {})
                    disabled = {name for name, enabled in s_states.items() if enabled is False}
                    res = target_agent.skill_manager.cascade_match_skills(
                        q, disabled_skills=disabled, max_skills=max_sk, max_chars=max_ch
                    )
                self._send_json(200, {"ok": True, **res})
                return
            if self.path == "/api/wide-research":
                items = body.get("items") or body.get("items_json") or []
                items_str = json.dumps(items, ensure_ascii=False) if isinstance(items, list) else str(items)
                tpl = str(body.get("task_template") or "Research {item} and summarize key findings.")
                out_file = str(body.get("output_filename") or "").strip()
                workers = int(body.get("max_workers") or 4)
                with target_lock:
                    raw_res = target_agent.tools.execute("wide_research", {
                        "items_json": items_str,
                        "task_template": tpl,
                        "output_filename": out_file,
                        "max_workers": workers,
                    })
                try:
                    parsed = json.loads(raw_res)
                except Exception:
                    parsed = {"raw": raw_res}
                self._send_json(200, {"ok": True, **parsed})
                return
            if self.path == "/api/session/branch":
                src_sid = str(body.get("target_session_id") or target_agent.session_id).strip()
                up_to = body.get("up_to_index")
                up_to_int = int(up_to) if up_to is not None else None
                new_title = str(body.get("title") or "").strip()
                with target_lock:
                    info = target_agent.session_store.branch_session(
                        src_sid, up_to_index=up_to_int, new_title=new_title
                    )
                    new_sid = info["session_id"]
                    tenant_manager.get_conversation_agent(tenant_id, new_sid, create_isolated=True)
                    tenant_manager.get_agent_and_lock(tenant_id)[0].session_id = new_sid
                    # Inherit project assignment if source session belongs to a project
                    pstate = _profile_state_for(target_agent, user_id)
                    smap = pstate.setdefault("session_projects", {})
                    if src_sid in smap:
                        smap[new_sid] = smap[src_sid]
                        _save_profile_state(target_agent.config.profile_dir, pstate)
                self._send_json(200, {"ok": True, **info})
                return
            if self.path == "/api/session/switch":
                sid = str(body.get("session_id", "")).strip()
                if not sid:
                    self._send_json(400, {"error": "session_id is required"})
                    return
                try:
                    switched_agent, switched_lock = tenant_manager.get_conversation_agent(tenant_id, sid)
                except (KeyError, ValueError):
                    self._send_json(404, {"error": "Conversation not found"})
                    return
                with switched_lock:
                    rows = switched_agent.session_store.get_session_messages(sid)
                    meta = switched_agent.session_store.get_session_meta(sid)
                tenant_manager.get_agent_and_lock(tenant_id)[0].session_id = sid
                self._send_json(200, {"switched": True, "session_id": sid, "meta": meta, "messages_count": len(rows)})
                return
            if self.path == "/api/cache/clear":
                import sqlite3 as _sql
                with target_lock:
                    with managed_connection(_sql.connect(target_agent.llm_cache.db_path)) as conn:
                        conn.execute("DELETE FROM llm_cache")
                        conn.commit()
                    target_agent.llm_cache.hits = 0
                    target_agent.llm_cache.misses = 0
                    st = target_agent.llm_cache.stats()
                self._send_json(200, {"cleared": True, "cache": st})
                return
            if self.path == "/api/browser/cookies/clear":
                with target_lock:
                    if hasattr(target_agent, "browser"):
                        target_agent.browser.clear_cookies()
                    pstate = _profile_state_for(target_agent, user_id)
                    pstate.setdefault("cloud_browser", {})["cookies"] = []
                    _save_profile_state(target_agent.config.profile_dir, pstate)
                self._send_json(200, {"ok": True})
                return
            if self.path == "/api/data-controls/action":
                action = str(body.get("action") or "")
                sid = str(body.get("target_session_id") or body.get("session_id") or "")
                fname = urllib.parse.unquote(str(body.get("file_name") or "")).strip()
                with target_lock:
                    if action == "unarchive" and sid:
                        target_agent.session_store.update_session_meta(sid, archived=False)
                    elif action == "archive" and sid:
                        target_agent.session_store.update_session_meta(sid, archived=True)
                    elif action == "unshare" and sid:
                        if hasattr(target_agent.session_store, "set_share_mode"):
                            target_agent.session_store.set_share_mode(sid, "only_me")
                    elif action == "delete_file" and fname:
                        ws = target_agent.config.workspace_dir.resolve()
                        target = (ws / fname).resolve()
                        if target.is_relative_to(ws) and target.is_file():
                            target.unlink()
                    elif action == "delete_app" and fname and hasattr(target_agent, "webapp_host"):
                        target_agent.webapp_host.delete_app(fname)
                self._send_json(200, {"ok": True})
                return
            if self.path == "/api/webhooks/slack":
                if body.get("type") == "url_verification":
                    self._send_json(200, {"challenge": body.get("challenge", "")})
                    return
                ev = body.get("event") or {}
                if ev.get("bot_id"):
                    self._send_json(200, {"ok": True, "ignored": "bot_message"})
                    return
                text = str(ev.get("text") or body.get("text") or "").strip()
                channel = str(ev.get("channel") or body.get("channel") or "")
                sender = str(ev.get("user") or body.get("user_name") or "slack_user")
                if not text:
                    self._send_json(200, {"ok": True, "ignored": "empty"})
                    return
                try:
                    with target_lock:
                        reply = target_agent.run(f"[Slack from {sender}] {text}")
                except Exception as exc:
                    self._send_json(502, {"ok": False, "error": _safe_err(exc)})
                    return
                with target_lock:
                    pstate = _profile_state_for(target_agent, user_id)
                    integ = pstate.setdefault("integrations", {})
                    integ.setdefault("log", []).insert(0, {
                        "platform": "Slack", "sender": sender, "text": text, "reply": str(reply)[:400],
                        "ts": time.strftime("%Y-%m-%d %H:%M"),
                    })
                    integ["log"] = integ["log"][:30]
                    _save_profile_state(target_agent.config.profile_dir, pstate)
                    slack_cfg = integ.get("slack", {})
                    tok = str(slack_cfg.get("webhook") or slack_cfg.get("bot_token") or "")
                outbound = {"attempted": False, "reason": "no_saved_target"}
                if body.get("skip_outbound"):
                    outbound = {"attempted": False, "reason": "skip_outbound"}
                elif tok:
                    sent = MessagingWebhookBridge.send_slack(tok, str(reply), channel=channel)
                    outbound = {**(sent if isinstance(sent, dict) else {"ok": bool(sent)}), "attempted": True}
                self._send_json(200, {"ok": True, "reply": str(reply), "outbound": outbound})
                return
            if self.path == "/api/webhooks/telegram":
                msg = body.get("message") or body.get("edited_message") or {}
                text = str(msg.get("text") or "").strip()
                chat_id = (msg.get("chat") or {}).get("id")
                sender = str((msg.get("from") or {}).get("username") or (msg.get("from") or {}).get("id") or "telegram_user")
                if not text:
                    self._send_json(200, {"ok": True, "ignored": "empty"})
                    return
                try:
                    with target_lock:
                        reply = target_agent.run(f"[Telegram from {sender}] {text}")
                except Exception as exc:
                    self._send_json(502, {"ok": False, "error": _safe_err(exc)})
                    return
                with target_lock:
                    pstate = _profile_state_for(target_agent, user_id)
                    integ = pstate.setdefault("integrations", {})
                    integ.setdefault("log", []).insert(0, {
                        "platform": "Telegram", "sender": sender, "text": text, "reply": str(reply)[:400],
                        "ts": time.strftime("%Y-%m-%d %H:%M"),
                    })
                    integ["log"] = integ["log"][:30]
                    _save_profile_state(target_agent.config.profile_dir, pstate)
                    tg_token = str(integ.get("cue_apps", {}).get("telegram_token") or "")
                outbound = {"attempted": False, "reason": "no_saved_target"}
                if body.get("skip_outbound"):
                    outbound = {"attempted": False, "reason": "skip_outbound"}
                elif tg_token and chat_id:
                    sent = MessagingWebhookBridge.send_telegram(tg_token, chat_id, str(reply))
                    outbound = {**(sent if isinstance(sent, dict) else {"ok": bool(sent)}), "attempted": True}
                elif tg_token:
                    outbound = {"attempted": False, "reason": "missing_chat_id"}
                self._send_json(200, {"ok": True, "reply": str(reply), "outbound": outbound})
                return
            if self.path == "/api/webhooks/cue":
                platform = str(body.get("platform") or "Cue")
                sender = str(body.get("sender") or "user")
                text = str(body.get("message") or body.get("text") or "").strip()
                if not text:
                    self._send_json(400, {"ok": False, "error": "message is required"})
                    return
                try:
                    with target_lock:
                        reply = target_agent.run(f"[{platform} from {sender}] {text}")
                except Exception as exc:
                    self._send_json(502, {"ok": False, "error": _safe_err(exc)})
                    return
                with target_lock:
                    pstate = _profile_state_for(target_agent, user_id)
                    integ = pstate.setdefault("integrations", {})
                    integ.setdefault("log", []).insert(0, {
                        "platform": platform, "sender": sender, "text": text, "reply": str(reply)[:400],
                        "ts": time.strftime("%Y-%m-%d %H:%M"),
                    })
                    integ["log"] = integ["log"][:30]
                    _save_profile_state(target_agent.config.profile_dir, pstate)
                    wh = str(body.get("reply_webhook") or integ.get("cue_apps", {}).get("webhook") or "")
                outbound = {"attempted": False, "reason": "no_saved_target"}
                if body.get("skip_outbound"):
                    outbound = {"attempted": False, "reason": "skip_outbound"}
                elif wh:
                    sent = MessagingWebhookBridge.post_json(wh, {"platform": platform, "reply": str(reply)})
                    outbound = {**(sent if isinstance(sent, dict) else {"ok": bool(sent)}), "attempted": True}
                self._send_json(200, {"ok": True, "reply": str(reply), "outbound": outbound})
                return
            if self.path == "/api/connectors":
                action = str(body.get("action") or "toggle")
                with target_lock:
                    cfile = target_agent.config.profile_dir / "connectors.json"
                    items = _load_connectors(target_agent.config.profile_dir)
                    if action == "add":
                        name = str(body.get("name") or "").strip()
                        if not name:
                            self._send_json(400, {"error": "Connector name is required"})
                            return
                        cid = re.sub(r"[^a-z0-9_-]+", "_", name.lower()).strip("_") or f"custom_{len(items)}"
                        existing = next((it for it in items if it.get("id") == cid), None)
                        if existing is not None:
                            existing["connected"] = True
                            existing["enabled"] = True
                        else:
                            items.append({"id": cid, "name": name, "badge": "MCP", "connected": True, "enabled": True})
                    elif action == "toggle":
                        cid = str(body.get("id") or "").strip()
                        target_item = next((it for it in items if it.get("id") == cid), None)
                        if target_item is None:
                            self._send_json(404, {"error": "Connector not found"})
                            return
                        target_item["connected"] = True
                        if "enabled" in body:
                            target_item["enabled"] = bool(body["enabled"])
                        else:
                            target_item["enabled"] = not bool(target_item.get("enabled"))
                    else:
                        self._send_json(400, {"error": "Unknown connector action"})
                        return
                    cfile.parent.mkdir(parents=True, exist_ok=True)
                    cfile.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
                self._send_json(200, {"ok": True, "connectors": items})
                return
            if self.path == "/api/integrations/send":
                platform = str(body.get("platform") or "Slack")
                text = str(body.get("text") or "").strip()
                with target_lock:
                    pstate = _profile_state_for(target_agent, user_id)
                    integ = pstate.get("integrations", {})
                if platform == "Slack":
                    tok = str(body.get("target") or integ.get("slack", {}).get("webhook") or "")
                    res = MessagingWebhookBridge.send_slack(tok, text, channel=str(body.get("channel") or ""))
                elif platform == "Telegram":
                    tok = str(body.get("target") or integ.get("cue_apps", {}).get("telegram_token") or "")
                    res = MessagingWebhookBridge.send_telegram(tok, body.get("chat_id"), text)
                else:
                    wh = str(body.get("target") or integ.get("cue_apps", {}).get("webhook") or "")
                    res = MessagingWebhookBridge.post_json(wh, {"text": text})
                self._send_json(200 if res.get("ok") else 400, res)
                return
            if self.path == "/api/computer/pair":
                kind = str(body.get("kind") or "local")
                name = str(body.get("name") or "").strip()
                if not name:
                    self._send_json(400, {"ok": False, "error": "Device name is required."})
                    return
                with target_lock:
                    pstate = _profile_state_for(target_agent, user_id)
                    mc = pstate.setdefault("my_computer", {"local_devices": [], "cloud_computers": []})
                    if kind == "cloud":
                        entry = {
                            "name": name,
                            "image": str(body.get("image") or "python:3.11-slim"),
                            "docker_available": SystemDeviceManager.get_host_telemetry().get("docker_available", False),
                            "created_at": time.strftime("%Y-%m-%d %H:%M"),
                        }
                        mc.setdefault("cloud_computers", []).append(entry)
                    else:
                        entry = {
                            "name": name,
                            "host": str(body.get("host") or "localhost"),
                            "token": SystemDeviceManager.issue_pairing_token(),
                            "created_at": time.strftime("%Y-%m-%d %H:%M"),
                        }
                        mc.setdefault("local_devices", []).append(entry)
                    _save_profile_state(target_agent.config.profile_dir, pstate)
                self._send_json(200, {"ok": True, "entry": entry})
                return
            if self.path == "/api/phone/command":
                serial = str(body.get("serial") or "").strip()
                cmd = str(body.get("command") or "").strip()
                res = SystemDeviceManager.run_adb_shell(serial, cmd)
                self._send_json(200 if res.get("ok") else 400, res)
                return
            if self.path == "/api/wallet/budget":
                limit_val = float(body.get("budget_limit_usd") or 0.0)
                with target_lock:
                    pstate = _profile_state_for(target_agent, user_id)
                    pstate.setdefault("wallet", {})["budget_limit_usd"] = max(0.0, limit_val)
                    _save_profile_state(target_agent.config.profile_dir, pstate)
                self._send_json(200, {"ok": True, "budget_limit_usd": max(0.0, limit_val)})
                return
            if self.path == "/api/account/update":
                wants_email = bool(str(body.get("email") or "").strip())
                wants_password = bool(body.get("new_password"))
                if not user_id and (wants_email or wants_password):
                    self._send_json(400, {"error": "Sign in to an account to change email or password."})
                    return
                with target_lock:
                    updated_acct = None
                    if user_id:
                        try:
                            updated_acct = tenant_manager.account_manager.update_account(
                                user_id,
                                email=str(body.get("email") or "").strip() or None,
                                new_password=body.get("new_password"),
                                current_password=body.get("current_password"),
                            )
                        except ValueError as exc:
                            self._send_json(400, {"error": str(exc)})
                            return
                    pstate = _profile_state_for(target_agent, user_id)
                    prefs = pstate.setdefault("preferences", {})
                    if body.get("name"):
                        prefs["name"] = str(body["name"]).strip()
                    if updated_acct and updated_acct.get("email"):
                        prefs["email"] = str(updated_acct["email"])
                    _save_profile_state(target_agent.config.profile_dir, pstate)
                self._send_json(200, {"ok": True, "preferences": prefs, "account": updated_acct})
                return
            if self.path == "/api/account/logout":
                with target_lock:
                    if hasattr(target_agent, "reset"):
                        target_agent.reset()
                auth_hdr = self.headers.get("Authorization", "")
                raw_tok = auth_hdr[7:].strip() if auth_hdr.lower().startswith("bearer ") else self._extract_cookie_token()
                if raw_tok:
                    tenant_manager.account_manager.revoke_api_key(raw_tok)
                self._send_json(200, {"ok": True, "logged_out": True}, extra_headers={"Set-Cookie": self._auth_cookie("", 0)})
                return
            if self.path == "/api/account/delete":
                with target_lock:
                    deleted_acct = False
                    if user_id:
                        deleted_acct = tenant_manager.account_manager.delete_account(user_id)
                    pfile = target_agent.config.profile_dir / "profile_state.json"
                    if pfile.is_file():
                        pfile.unlink()
                    if hasattr(target_agent, "reset"):
                        target_agent.reset()
                self._send_json(
                    200,
                    {"ok": True, "deleted_account": deleted_acct},
                    extra_headers={"Set-Cookie": self._auth_cookie("", 0)},
                )
                return
            if self.path == "/api/files/write":
                rel_name = urllib.parse.unquote(str(body.get("name") or "")).strip()
                content = str(body.get("content") or "")
                if not rel_name:
                    self._send_json(400, {"error": "File name is required"})
                    return
                with target_lock:
                    ws = target_agent.config.workspace_dir.resolve()
                    target = (ws / rel_name).resolve()
                    if not target.is_relative_to(ws):
                        self._send_json(403, {"error": "Access outside workspace is denied"})
                        return
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(content, encoding="utf-8")
                self._send_json(200, {"ok": True, "name": rel_name, "size": len(content)})
                return
            if self.path == "/api/memory":
                action = str(body.get("action") or "remember").strip().lower()
                try:
                    with target_lock:
                        ltm = target_agent.long_term_memory
                        if action == "remember":
                            sc = str(body.get("scope") or "user").strip().lower() or "user"
                            pid = str(body.get("project_id") or "").strip()
                            if sc == "project" and not pid:
                                pid = target_agent._active_project_id()
                            item = ltm.remember(
                                str(body.get("content") or ""),
                                scope=sc,
                                project_id=pid,
                                session_id=str(body.get("session_id") or target_agent.session_id),
                                category=str(body.get("category") or "fact"),
                                key=str(body.get("key") or ""),
                                tags=body.get("tags"),
                                source=str(body.get("source") or "api"),
                                confidence=float(body.get("confidence", 0.85)),
                                importance=float(body.get("importance", 0.7)),
                                supersedes=str(body.get("supersedes") or ""),
                            )
                            self._send_json(200, {"ok": True, "result": item})
                            return
                        if action == "patch":
                            patch_kwargs: Dict[str, Any] = {"memory_id": str(body.get("memory_id") or "")}
                            for field in ("content", "category", "tags", "confidence", "importance"):
                                if body.get(field) is not None:
                                    patch_kwargs[field] = body[field]
                            res = ltm.patch(**patch_kwargs)
                            self._send_json(200 if not res.get("error") else 400, {"ok": not res.get("error"), "result": res})
                            return
                        if action == "forget":
                            res = ltm.forget(
                                memory_id=str(body.get("memory_id") or ""),
                                key=str(body.get("key") or ""),
                                content=str(body.get("content") or ""),
                                scope=str(body.get("scope") or ""),
                                project_id=body.get("project_id") if body.get("project_id") else None,
                            )
                            self._send_json(200, {"ok": True, "result": res})
                            return
                        if action == "summarize":
                            sid = str(body.get("session_id") or target_agent.session_id)
                            res = auto_summarize_session(
                                target_agent.session_store,
                                ltm,
                                sid,
                                min_messages=int(body.get("min_messages") or 1),
                                project_id=str(body.get("project_id") or ""),
                                force=bool(body.get("force", False)),
                            )
                            self._send_json(200, {"ok": True, "result": res})
                            return
                    self._send_json(400, {"ok": False, "error": f"Unknown memory action: {action}"})
                except Exception as exc:
                    self._send_json(400, {"ok": False, "error": _safe_err(exc)})
                return
            if self.path.startswith("/api/projects/") and self.path.endswith("/memory"):
                segs = [s for s in self.path.split("/") if s]
                if len(segs) == 4 and segs[0] == "api" and segs[1] == "projects" and segs[3] == "memory":
                    pid = segs[2]
                    action = str(body.get("action") or "learn").strip().lower()
                    try:
                        with target_lock:
                            if action == "clear":
                                target_agent.project_memory.clear(pid)
                                self._send_json(200, {"ok": True, "project_id": pid, "items": []})
                                return
                            if not str(body.get("content") or "").strip():
                                self._send_json(400, {"ok": False, "error": "Memory content is required"})
                                return
                            item = target_agent.project_memory.learn(
                                project_id=pid,
                                category=str(body.get("category") or "fact"),
                                content=str(body.get("content") or ""),
                                source="api",
                            )
                        self._send_json(200, {"ok": True, "item": item})
                    except Exception as exc:
                        self._send_json(400, {"error": str(exc)})
                    return
            if self.path == "/api/projects":
                action = str(body.get("action") or "create")
                with target_lock:
                    pstate = _profile_state_for(target_agent, user_id)
                    projs = pstate.setdefault("projects", [])
                    smap = pstate.setdefault("session_projects", {})
                    if action == "create":
                        pname = str(body.get("name") or "").strip()
                        if not pname:
                            self._send_json(400, {"ok": False, "error": "Project name is required"})
                            return
                        entry = next(
                            (p for p in projs if str(p.get("name") or "").strip().lower() == pname.lower()),
                            None,
                        )
                        if entry is None:
                            entry = {
                                "id": f"proj_{int(time.time() * 1000)}",
                                "name": pname,
                                "instructions": str(body.get("instructions") or "").strip(),
                                "created_at": time.strftime("%Y-%m-%d %H:%M"),
                            }
                            projs.append(entry)
                        if body.get("assign_current", True):
                            sid = self._project_session_id(target_agent, body)
                            smap[sid] = entry["id"]
                            target_agent.session_store.update_session_meta(
                                sid, project_name=entry["name"]
                            )
                        if body.get("bind_legacy_sessions"):
                            for legacy_sid in target_agent.session_store.session_ids_for_project(entry["name"]):
                                smap[legacy_sid] = entry["id"]
                        _save_profile_state(target_agent.config.profile_dir, pstate)
                        self._send_json(200, {"ok": True, "project": entry})
                        return
                    elif action == "update":
                        pid = str(body.get("project_id") or "")
                        entry = next((p for p in projs if p.get("id") == pid), None)
                        if entry is None:
                            self._send_json(404, {"ok": False, "error": "Project not found"})
                            return
                        old_name = str(entry.get("name") or "")
                        if "name" in body:
                            new_name = str(body.get("name") or "").strip()
                            if not new_name:
                                self._send_json(400, {"ok": False, "error": "Project name is required"})
                                return
                            duplicate = any(
                                p.get("id") != pid
                                and str(p.get("name") or "").strip().lower() == new_name.lower()
                                for p in projs
                            )
                            if duplicate:
                                self._send_json(400, {"ok": False, "error": "A project with this name already exists"})
                                return
                            entry["name"] = new_name
                        if "instructions" in body:
                            entry["instructions"] = str(body.get("instructions") or "").strip()
                        if entry.get("name") != old_name:
                            linked = {sid for sid, mapped in smap.items() if mapped == pid}
                            for sid in linked:
                                target_agent.session_store.update_session_meta(
                                    sid, project_name=str(entry.get("name") or "")
                                )
                            target_agent.session_store.rename_project_meta(
                                old_name, str(entry.get("name") or "")
                            )
                        _save_profile_state(target_agent.config.profile_dir, pstate)
                        self._send_json(200, {"ok": True, "project": entry})
                        return
                    elif action == "assign":
                        pid = str(body.get("project_id") or "")
                        sid = self._project_session_id(target_agent, body)
                        if pid:
                            pname = next((str(p.get("name") or "") for p in projs if p.get("id") == pid), "")
                            if not pname:
                                self._send_json(404, {"ok": False, "error": "Project not found"})
                                return
                            smap[sid] = pid
                            target_agent.session_store.update_session_meta(sid, project_name=pname)
                        else:
                            smap.pop(sid, None)
                            target_agent.session_store.update_session_meta(sid, project_name="")
                        _save_profile_state(target_agent.config.profile_dir, pstate)
                        self._send_json(200, {"ok": True, "project_id": pid, "project_name": pname if pid else ""})
                        return
                    elif action == "delete":
                        pid = str(body.get("project_id") or "")
                        entry = next((p for p in projs if p.get("id") == pid), None)
                        if entry is None:
                            self._send_json(404, {"ok": False, "error": "Project not found"})
                            return
                        old_name = str(entry.get("name") or "")
                        pstate["projects"] = [p for p in projs if p.get("id") != pid]
                        unlinked = {sid for sid, mapped in list(smap.items()) if mapped == pid}
                        for sid in unlinked:
                            smap.pop(sid, None)
                            target_agent.session_store.update_session_meta(sid, project_name="")
                        target_agent.session_store.clear_project_meta(old_name)
                        try:
                            target_agent.project_memory.clear(pid)
                        except Exception:
                            pass
                        _save_profile_state(target_agent.config.profile_dir, pstate)
                        self._send_json(200, {"ok": True})
                        return
                self._send_json(400, {"ok": False, "error": "Unknown action"})
                return
            if self.path == "/api/profile/state":
                with target_lock:
                    pstate = _profile_state_for(target_agent, user_id)
                    previous_items = (pstate.get("knowledge") or {}).get("items", [])
                    previous_knowledge_items = list(previous_items) if isinstance(previous_items, list) else []
                    for section in (
                        "knowledge", "mail_ethos", "cloud_browser", "integrations",
                        "email_agent", "phone_agent", "my_computer", "wallet",
                        "voice_dictionary", "preferences", "skill_states", "custom_skills"
                    ):
                        if section in body:
                            if isinstance(pstate.get(section), dict) and isinstance(body[section], dict):
                                pstate[section].update(body[section])
                            else:
                                pstate[section] = body[section]
                    if "knowledge" in body and hasattr(target_agent, "knowledge_base"):
                        try:
                            _sync_profile_knowledge(target_agent, pstate, previous_knowledge_items)
                        except Exception as exc:
                            self._send_json(500, {"error": f"Could not synchronize knowledge index: {_safe_err(exc)}"})
                            return
                    _save_profile_state(target_agent.config.profile_dir, pstate)
                    safe_state = json.loads(json.dumps(pstate))
                    safe_ea = safe_state.get("email_agent")
                    if isinstance(safe_ea, dict) and "password" in safe_ea:
                        safe_ea["has_password"] = bool(safe_ea.pop("password"))
                self._send_json(200, safe_state)
                return
            if self.path == "/api/skills/manage":
                with target_lock:
                    pstate = _profile_state_for(target_agent, user_id)
                    action = str(body.get("action") or "toggle")
                    name = str(body.get("name") or "").strip()
                    if action == "toggle" and name:
                        pstate.setdefault("skill_states", {})[name] = bool(body.get("enabled", True))
                    elif action == "create" and name:
                        desc = str(body.get("description") or "").strip() or "Custom user workflow skill."
                        pstate.setdefault("custom_skills", []).append({
                            "name": name,
                            "description": desc,
                            "category": str(body.get("category") or "Personal"),
                            "updated_at": "Dec 5, 2026",
                        })
                        pstate.setdefault("skill_states", {})[name] = True
                        slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", name.lower()).strip("-") or "custom-skill"
                        sdir = target_agent.config.skills_dir / slug
                        sdir.mkdir(parents=True, exist_ok=True)
                        (sdir / "SKILL.md").write_text(
                            f"---\nname: {name}\ndescription: {desc}\n---\n# {name}\n{desc}\n",
                            encoding="utf-8",
                        )
                    elif action == "delete" and name:
                        before = pstate.get("custom_skills", [])
                        remaining = [c for c in before if c.get("name") != name]
                        if len(remaining) != len(before):
                            slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", name.lower()).strip("-") or "custom-skill"
                            skills_root = target_agent.config.skills_dir.resolve()
                            sdir = (skills_root / slug).resolve()
                            if sdir.parent == skills_root and sdir.is_dir():
                                shutil.rmtree(sdir, ignore_errors=True)
                            pstate["custom_skills"] = remaining
                            pstate.setdefault("skill_states", {}).pop(name, None)
                    _save_profile_state(target_agent.config.profile_dir, pstate)
                self._send_json(200, {"ok": True, "state": pstate})
                return
            if self.path == "/api/email/send":
                with target_lock:
                    pstate = _profile_state_for(target_agent, user_id)
                    ea = pstate.get("email_agent", {})
                    addr = str(body.get("address") or ea.get("address") or "")
                    pwd = str(body.get("password") or ea.get("password") or "")
                    host = str(body.get("smtp_host") or ea.get("smtp_host") or "")
                    port = int(body.get("smtp_port") or ea.get("smtp_port") or 465)
                res = EmailGateway.send_email(
                    address=addr,
                    password=pwd,
                    smtp_host=host,
                    smtp_port=port,
                    to_addr=str(body.get("to") or ""),
                    subject=str(body.get("subject") or ""),
                    body=str(body.get("body") or ""),
                )
                self._send_json(200 if res.get("ok") else 400, res)
                return
            if self.path == "/api/email/sync":
                with target_lock:
                    pstate = _profile_state_for(target_agent, user_id)
                    ea = pstate.get("email_agent", {})
                    addr = str(body.get("address") or ea.get("address") or "")
                    pwd = str(body.get("password") or ea.get("password") or "")
                    host = str(body.get("imap_host") or ea.get("imap_host") or "")
                    port = int(body.get("imap_port") or ea.get("imap_port") or 993)
                res = EmailGateway.fetch_inbox(address=addr, password=pwd, imap_host=host, imap_port=port)
                if res.get("ok"):
                    with target_lock:
                        pstate = _profile_state_for(target_agent, user_id)
                        pstate.setdefault("email_agent", {})["inbox"] = res.get("messages", [])
                        _save_profile_state(target_agent.config.profile_dir, pstate)
                self._send_json(200 if res.get("ok") else 400, res)
                return
            if self.path == "/api/mail-ethos/trigger":
                with target_lock:
                    pstate = _profile_state_for(target_agent, user_id)
                    me = pstate.setdefault("mail_ethos", {})
                    sender = str(body.get("sender") or pstate.get("preferences", {}).get("email") or me.get("address", "")).strip()
                    approved = [s.lower() for s in me.get("approved_senders", []) if s]
                    if approved and sender.lower() not in approved:
                        self._send_json(403, {"ok": False, "error": f"Sender '{sender}' is not in approved_senders."})
                        return
                    to_alias = str(body.get("to") or me.get("address", "")).strip()
                    subject = str(body.get("subject") or "Email Task").strip()
                    content = str(body.get("body") or "").strip()
                    wf_inst = ""
                    for wf in me.get("workflows", []):
                        if wf.get("alias") and wf.get("alias").lower() == to_alias.lower():
                            wf_inst = wf.get("instruction", "")
                            break
                    entry_id = f"mail_{int(time.time() * 1000)}"
                    entry = {
                        "id": entry_id,
                        "sender": sender,
                        "to": to_alias,
                        "subject": subject,
                        "body": content,
                        "status": "running",
                        "result": "",
                        "created_at": time.strftime("%Y-%m-%d %H:%M"),
                    }
                    me.setdefault("inbox", []).insert(0, entry)
                    _save_profile_state(target_agent.config.profile_dir, pstate)

                task_prompt = f"[Mail Ethos Task from {sender}]\nSubject: {subject}\n"
                if wf_inst:
                    task_prompt += f"Workflow Instruction: {wf_inst}\n"
                task_prompt += f"Body:\n{content}"

                def _exec_mail_task():
                    try:
                        with target_lock:
                            reply = target_agent.run(task_prompt)
                            st = _profile_state_for(target_agent, user_id)
                            for it in st.get("mail_ethos", {}).get("inbox", []):
                                if it.get("id") == entry_id:
                                    it["status"] = "completed"
                                    it["result"] = str(reply)
                                    break
                            _save_profile_state(target_agent.config.profile_dir, st)
                    except Exception as exc:
                        with target_lock:
                            st = _profile_state_for(target_agent, user_id)
                            for it in st.get("mail_ethos", {}).get("inbox", []):
                                if it.get("id") == entry_id:
                                    it["status"] = "failed"
                                    it["result"] = _safe_err(exc)
                                    break
                            _save_profile_state(target_agent.config.profile_dir, st)

                if body.get("run_sync", True):
                    _exec_mail_task()
                    with target_lock:
                        st = _profile_state_for(target_agent, user_id)
                        updated_entry = next((it for it in st.get("mail_ethos", {}).get("inbox", []) if it.get("id") == entry_id), entry)
                    self._send_json(200, {"ok": True, "entry": updated_entry})
                else:
                    threading.Thread(target=_exec_mail_task, daemon=True).start()
                    self._send_json(200, {"ok": True, "entry": entry})
                return
            if self.path == "/api/settings":
                with target_lock:
                    cfg = target_agent.config
                    if "enable_reflection" in body:
                        cfg.enable_reflection = bool(body["enable_reflection"])
                    if "auto_checkpoint" in body:
                        cfg.auto_checkpoint = bool(body["auto_checkpoint"])
                    if "enable_cache" in body:
                        cfg.enable_cache = bool(body["enable_cache"])
                    out = {
                        "enable_reflection": cfg.enable_reflection,
                        "auto_checkpoint": cfg.auto_checkpoint,
                        "enable_cache": cfg.enable_cache,
                    }
                self._send_json(200, out)
                return
            if self.path == "/api/session/delete":
                with target_lock:
                    deleted_sid = target_agent.session_id
                    deleted = target_agent.session_store.delete_session(deleted_sid)
                    new_id = target_agent.session_store.new_session(title="interactive")
                tenant_manager.discard_conversation_agent(tenant_id, deleted_sid)
                tenant_manager.get_conversation_agent(tenant_id, new_id, create_isolated=True)
                tenant_manager.get_agent_and_lock(tenant_id)[0].session_id = new_id
                self._send_json(200, {"deleted": deleted, "new_session_id": new_id})
                return
            if self.path == "/api/cron" or self.path.startswith("/api/cron/"):
                segments = [segment for segment in self.path.split("/") if segment]
                job_id = segments[2] if len(segments) == 3 else ""
                action = str(body.get("action") or ("update" if job_id else "create")).strip().lower()
                try:
                    with target_lock:
                        if action == "create":
                            name = str(body.get("name", "مهمة مجدولة")).strip()
                            prompt = str(body.get("prompt", "")).strip()
                            recurrence = str(body.get("recurrence", "daily")).strip().lower()
                            every_min = int(body.get("interval_minutes") or (
                                1440 if recurrence == "daily" else 10080 if recurrence == "weekly" else 60
                            ))
                            if not prompt:
                                self._send_json(400, {"error": "prompt is required"})
                                return
                            run_immediately = bool(body.get("run_immediately") or body.get("run_now"))
                            job = target_agent.cron_scheduler.add_job(
                                name=name,
                                prompt=prompt,
                                interval_minutes=every_min,
                                run_immediately=run_immediately,
                                recurrence=recurrence,
                                time=str(body.get("time", "08:00")),
                                timezone_name=str(body.get("timezone") or "UTC"),
                                weekday=body.get("weekday", -1),
                                never_ends=bool(body.get("never_ends", True)),
                                skip_confirmations=bool(body.get("skip_confirmations", False)),
                                project=str(body.get("project", "")),
                                run_option=str(body.get("run_option", "same")),
                                agent=str(body.get("agent", "Ethos")),
                                sandbox=str(body.get("sandbox", "auto")),
                            )
                            self._send_json(201, {"status": "scheduled", "job": job})
                            return
                        if not job_id:
                            job_id = str(body.get("job_id") or "").strip()
                        if not job_id:
                            self._send_json(400, {"error": "job_id is required"})
                            return
                        if action in {"run", "run_now", "run-now"}:
                            job = target_agent.cron_scheduler.request_run(job_id)
                            if job is None:
                                self._send_json(404, {"error": "Scheduled task not found"})
                                return
                            self._send_json(200, {"ok": True, "queued": True, "job": job})
                            return
                        if action in {"delete", "remove"}:
                            deleted = target_agent.cron_scheduler.delete_job(job_id)
                            if not deleted:
                                self._send_json(404, {"error": "Scheduled task not found"})
                                return
                            self._send_json(200, {"ok": True, "deleted": job_id})
                            return
                        if action in {"toggle", "enable", "disable"}:
                            enabled = action == "enable" if action != "toggle" else bool(body.get("enabled", True))
                            job = target_agent.cron_scheduler.update_job(
                                job_id, {"enabled": enabled, "recalculate": False}
                            )
                        else:
                            updates = {key: value for key, value in body.items() if key not in {"action", "job_id"}}
                            job = target_agent.cron_scheduler.update_job(job_id, updates)
                        if job is None:
                            self._send_json(404, {"error": "Scheduled task not found"})
                            return
                    self._send_json(200, {"ok": True, "job": job})
                except (TypeError, ValueError) as exc:
                    self._send_json(400, {"error": str(exc)})
                except Exception as exc:
                    self._send_json(500, {"error": _safe_err(exc)})
                return
            if self.path == "/api/sessions/reset":
                with target_lock:
                    sid = target_agent.session_store.new_session(title="interactive")
                tenant_manager.get_conversation_agent(tenant_id, sid, create_isolated=True)
                tenant_manager.get_agent_and_lock(tenant_id)[0].session_id = sid
                self._send_json(200, {"status": "reset", "tenant_id": tenant_id, "session_id": sid})
                return

            if self.path == "/api/files":
                uploaded_files = body.get("__files") or []
                if uploaded_files:
                    uploaded = uploaded_files[0]
                    filename = str(uploaded.get("filename") or "").replace("\\", "/")
                    rel_name = Path(filename).name.strip()
                    content_bytes = uploaded.get("data")
                    if not rel_name or not isinstance(content_bytes, (bytes, bytearray)):
                        self._send_json(400, {"error": "A file name and content are required"})
                        return
                    with target_lock:
                        ws = target_agent.config.workspace_dir.resolve()
                        target_file = (ws / rel_name).resolve()
                        if not target_file.is_relative_to(ws):
                            self._send_json(403, {"error": "Invalid file path"})
                            return
                        target_file.parent.mkdir(parents=True, exist_ok=True)
                        target_file.write_bytes(bytes(content_bytes))
                        saved_size = target_file.stat().st_size
                    self._send_json(200, {"status": "uploaded", "name": target_file.name, "size": saved_size})
                    return
                rel_name = str(body.get("name", "")).strip()
                content = str(body.get("content", ""))
                if not rel_name:
                    self._send_json(400, {"error": "name is required"})
                    return
                with target_lock:
                    ws = target_agent.config.workspace_dir.resolve()
                    target_file = (ws / Path(rel_name).name).resolve()
                    if not target_file.is_relative_to(ws):
                        self._send_json(403, {"error": "Invalid file path"})
                        return
                    target_file.parent.mkdir(parents=True, exist_ok=True)
                    target_file.write_text(content, encoding="utf-8")
                    saved_size = target_file.stat().st_size
                self._send_json(200, {"status": "uploaded", "name": target_file.name, "size": saved_size})
                return

            if self.path == "/api/chat/confirm":
                confirmation_id = str(body.get("confirmation_id") or "").strip()
                if not confirmation_id or len(confirmation_id) > 128:
                    self._send_json(400, {"error": "A valid confirmation_id is required"})
                    return
                approved_raw = body.get("approved")
                if not isinstance(approved_raw, bool):
                    self._send_json(400, {"error": "approved must be a boolean"})
                    return
                approved = bool(approved_raw)
                now = time.time()
                pending: Optional[Dict[str, Any]] = None
                error_status = 0
                error_message = ""
                with pending_confirmations_lock:
                    _prune_expired_confirmations_locked(now)
                    pending = pending_confirmations.get(confirmation_id)
                    if pending is None:
                        error_status = 404
                        error_message = "Confirmation not found or already resolved."
                    elif (
                        str(pending.get("tenant_id") or "") != tenant_id
                        or str(pending.get("user_id") or "") != user_id
                        or str(pending.get("session_id") or "") != str(target_agent.session_id or "")
                    ):
                        error_status = 403
                        error_message = "Confirmation does not belong to this session."
                    else:
                        event = pending.get("event")
                        if event is None or event.is_set():
                            error_status = 409
                            error_message = "Confirmation was already resolved."
                        else:
                            pending["approved"] = approved
                            pending_confirmations.pop(confirmation_id, None)
                            event.set()
                if error_status:
                    self._send_json(error_status, {"error": error_message})
                    return
                try:
                    target_agent.audit_log.append({
                        "session_id": str(pending.get("session_id") or target_agent.session_id),
                        "tool": str(pending.get("tool") or ""),
                        "decision": "confirmation_approved" if approved else "confirmation_denied",
                        "confirmation_id": confirmation_id,
                        "confirmation": "approved" if approved else "denied",
                        "args": pending.get("arguments") if isinstance(pending.get("arguments"), dict) else {},
                    })
                except Exception:
                    pass
                self._send_json(200, {
                    "ok": True,
                    "confirmation_id": confirmation_id,
                    "approved": approved,
                })
                return

            if self.path == "/api/chat/cancel":
                request_id = str(body.get("request_id") or "").strip()
                if not request_id or len(request_id) > 128:
                    self._send_json(400, {"error": "A valid request_id is required"})
                    return
                # Cancellation must bypass the turn lock held by the active request.
                accepted = target_agent.cancel_turn(request_id)
                self._send_json(200, {"accepted": accepted, "request_id": request_id})
                return

            if self.path == "/api/chat/stream":
                if not self._check_user_quota(user_id):
                    return
                if not self._check_budget(tenant_id, target_agent, target_lock, user_id):
                    return
                resume_requested = bool(body.get("resume"))
                resume_session_id = str(body.get("resume_session_id") or "").strip()
                resumed_result: Optional[Dict[str, Any]] = None
                if resume_requested:
                    with target_lock:
                        resumed_result = target_agent.restore_checkpoint_for_resume(resume_session_id)
                    if not resumed_result.get("ok"):
                        err = str(resumed_result.get("error") or "No resumable task found.")
                        status_code = 404 if "no checkpoint" in err.lower() else 409
                        self._send_json(status_code, {"error": err})
                        return
                prompt = str(body.get("message", "")).strip()
                if not prompt and resume_requested:
                    prompt = "أكمل المهمة من حيث توقفت."
                if not prompt:
                    self._send_json(400, {"error": "message is required"})
                    return
                with target_lock:
                    voice_terms = _profile_state_for(target_agent, user_id).get("voice_dictionary") or []
                prompt = apply_voice_dictionary(prompt, voice_terms)
                request_id = str(body.get("request_id") or "").strip()
                if len(request_id) > 128:
                    self._send_json(400, {"error": "request_id is too long"})
                    return
                try:
                    control = target_agent.create_turn_control(request_id)
                except ValueError as exc:
                    self._send_json(409, {"error": str(exc)})
                    return
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("X-Accel-Buffering", "no")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()

                def send_evt(payload: Dict[str, Any]) -> None:
                    chunk = f"data: {json.dumps(payload, ensure_ascii=False)}\n\n".encode("utf-8")
                    try:
                        with stream_write_lock:
                            self.wfile.write(chunk)
                            self.wfile.flush()
                    except OSError:
                        control.cancel()
                        raise

                stream_write_lock = threading.Lock()
                heartbeat_stop = threading.Event()
                completion_sent = threading.Event()

                def send_heartbeats() -> None:
                    while not heartbeat_stop.wait(12):
                        try:
                            send_evt({"heartbeat": True, "status": "Waiting for the model response..."})
                        except OSError:
                            heartbeat_stop.set()
                            return

                if resumed_result is not None:
                    try:
                        send_evt({"resumed": resumed_result})
                    except OSError:
                        target_agent.release_turn_control(control)
                        return
                try:
                    send_evt({"status": "Sending request to the model...", "request_id": control.request_id})
                except OSError:
                    target_agent.release_turn_control(control)
                    return
                heartbeat_thread = threading.Thread(target=send_heartbeats, daemon=True)
                heartbeat_thread.start()

                def send_tok(tok: str) -> None:
                    # A model delta is provisional until the agent decides whether
                    # this response executes tools, needs revision, or is final.
                    send_evt({"draft_token": tok})

                def _peer_disconnected() -> bool:
                    try:
                        sock = self.connection
                        if sock is None:
                            return True
                        readable, _, _ = select.select([sock], [], [], 0)
                        if not readable:
                            return False
                        try:
                            peeked = sock.recv(1, socket.MSG_PEEK)
                        except (BlockingIOError, InterruptedError):
                            return False
                        return peeked == b""
                    except (OSError, ValueError):
                        return True

                try:
                    with cancellable_lock(target_lock, control):
                        prev_call = target_agent.on_tool_call
                        prev_res = target_agent.on_tool_result
                        prev_note = getattr(target_agent, 'on_progress_note', None)
                        prev_intro_token = getattr(target_agent, 'on_intro_token', None)
                        prev_stream_reset = getattr(target_agent, 'on_stream_reset', None)
                        prev_policy = target_agent.policy
                        prev_tools_policy = target_agent.tools.policy
                        turn_pending_ids: list[str] = []
                        execution_backend = target_agent.execution_backend
                        prev_environment_status = getattr(execution_backend, "on_environment_status", None)
                        if hasattr(execution_backend, "on_environment_status"):
                            execution_backend.on_environment_status = lambda message: send_evt({"tool_progress": str(message)})
                        last_args: Dict[str, Any] = {}

                        def _confirmation_handler(tool_name: str, args: Dict[str, Any], reason: str) -> bool:
                            raw_timeout = getattr(target_agent.config, "confirmation_timeout_seconds", 120)
                            if raw_timeout is None:
                                raw_timeout = 120
                            try:
                                timeout = max(0.0, float(raw_timeout))
                            except (TypeError, ValueError):
                                timeout = 120.0
                            sanitized_reason = _sanitize_confirmation_reason(reason)
                            now = time.time()
                            cid = f"conf-{uuid.uuid4().hex}"
                            event = threading.Event()
                            arguments_summary = _summarize_confirmation_arguments(args)
                            record = {
                                "id": cid,
                                "tenant_id": tenant_id,
                                "user_id": user_id,
                                "session_id": target_agent.session_id,
                                "tool": tool_name,
                                "reason": sanitized_reason,
                                "arguments": arguments_summary,
                                "event": event,
                                "approved": False,
                                "created_at": now,
                                "expires_at": now + timeout,
                            }
                            with pending_confirmations_lock:
                                if not _reserve_pending_confirmation_locked(record, now):
                                    return False
                            turn_pending_ids.append(cid)
                            deadline = time.monotonic() + timeout
                            try:
                                try:
                                    send_evt({
                                        "confirmation_required": {
                                            "id": cid,
                                            "tool": tool_name,
                                            "reason": sanitized_reason,
                                            "arguments": arguments_summary,
                                            "expires_in": timeout,
                                        }
                                    })
                                except OSError:
                                    return False
                                while True:
                                    remaining = deadline - time.monotonic()
                                    if remaining <= 0:
                                        with pending_confirmations_lock:
                                            if pending_confirmations.get(cid) is record and not event.is_set():
                                                pending_confirmations.pop(cid, None)
                                                record["approved"] = False
                                                record["timed_out"] = True
                                                event.set()
                                        break
                                    if event.wait(min(remaining, 0.05)):
                                        break
                                    if _peer_disconnected():
                                        control.cancel()
                                    control.check()
                                timed_out = False
                                approved = False
                                with pending_confirmations_lock:
                                    if record.get("timed_out"):
                                        timed_out = True
                                        record["approved"] = False
                                        pending_confirmations.pop(cid, None)
                                        event.set()
                                    elif event.is_set():
                                        approved = bool(record.get("approved"))
                                    elif deadline - time.monotonic() <= 0:
                                        timed_out = True
                                        record["approved"] = False
                                        record["timed_out"] = True
                                        pending_confirmations.pop(cid, None)
                                        event.set()
                                if timed_out:
                                    try:
                                        send_evt({"confirmation_timeout": {"id": cid, "tool": tool_name}})
                                    except OSError:
                                        control.cancel()
                                    return False
                                try:
                                    send_evt({"confirmation_resolved": {"id": cid, "approved": approved}})
                                except OSError:
                                    control.cancel()
                                    return False
                                return approved
                            except TurnCancelled:
                                record["approved"] = False
                                try:
                                    if not _peer_disconnected():
                                        send_evt({"confirmation_resolved": {"id": cid, "approved": False}})
                                except OSError:
                                    pass
                                raise
                            except BaseException:
                                record["approved"] = False
                                raise
                            finally:
                                with pending_confirmations_lock:
                                    pending_confirmations.pop(cid, None)
                                    if not event.is_set():
                                        record["approved"] = False
                                        event.set()

                        def _tool_icon(name: str) -> str:
                            if name in (
                                "run_linux_command", "run_python_code", "process_start", "process_input", "process_output",
                                "git_clone", "git_commit_and_push", "github_create_pr", "repo_inspect", "run_tests",
                                "lint", "typecheck", "git_diff", "git_revert_change", "repo_verify",
                            ):
                                return "terminal"
                            if name in ("write_workspace_file", "read_workspace_file", "deliver_file", "apply_patch"):
                                return "editor"
                            if name in ("browse_url", "browser_open", "browser_elements", "browser_click", "browser_fill", "browser_select", "browser_upload", "chrome_interact", "chrome_screenshot", "browser_screenshot", "browser_click_xy", "browser_scroll", "web_search", "deep_research"):
                                return "browser"
                            return "tool"

                        def _handle_tool_call(n: str, a: Dict[str, Any]) -> None:
                            if prev_call:
                                prev_call(n, a)
                            last_args[n] = a
                            explanation = str(a.get("explanation") or "").strip()
                            clean_args = {k: v for k, v in a.items() if k != "explanation"}
                            send_evt({"tool_call": {"name": n, "arguments": clean_args, "explanation": explanation}})
                            if n == "request_human_takeover":
                                send_evt({"human_takeover": {"reason": str(a.get("reason", "")), "url": str(a.get("url", ""))}})
                            send_evt({"tool_step": {"name": n, "call_id": getattr(target_agent, "_ui_call_id", ""), "icon": _tool_icon(n), "explanation": explanation, "arguments": clean_args}})
                            if n in (
                                "run_linux_command", "run_python_code", "process_start", "git_clone",
                                "git_commit_and_push", "github_create_pr", "repo_inspect", "run_tests",
                                "lint", "typecheck", "git_diff", "git_revert_change", "repo_verify",
                            ):
                                cmd = a.get("command") or a.get("code") or a.get("repo_url") or a.get("repo_dir") or a.get("path") or n
                                send_evt({"live_preview": {"tab": "terminal", "status": "running", "title": n, "command": str(cmd), "output": "جاري التنفيذ..."}})
                            elif n in ("write_workspace_file", "read_workspace_file", "apply_patch"):
                                fpath = str(a.get("path") or a.get("file_path") or a.get("repo_dir") or "")
                                content = str(a.get("content") or a.get("new_text") or a.get("patch") or "") if n in ("write_workspace_file", "apply_patch") else "جاري القراءة..."
                                send_evt({"live_preview": {"tab": "editor", "status": "running", "title": fpath or n, "path": fpath, "content": content[:6000]}})
                            elif n in ("browse_url", "browser_open", "browser_click", "browser_fill", "browser_select", "chrome_interact", "chrome_screenshot", "browser_screenshot", "browser_click_xy", "browser_scroll", "web_search", "deep_research"):
                                url = str(a.get("url") or a.get("query") or a.get("topic") or "")
                                send_evt({"live_preview": {"tab": "browser", "status": "running", "title": n, "url": url, "text": "جاري التصفح..."}})

                        def _handle_tool_res(n: str, r: str) -> None:
                            if prev_res:
                                prev_res(n, r)
                            send_evt({"tool_result": {"name": n, "call_id": getattr(target_agent, "_ui_call_id", ""), "state": getattr(target_agent, "_ui_tool_state", ""), "preview": r[:2000]}})
                            args = last_args.get(n, {})
                            if n == "deliver_file":
                                try:
                                    info = json.loads(r)
                                    if "download_url" in info:
                                        send_evt({"file": info})
                                except Exception:
                                    pass
                            elif n in ("public_preview_start", "webapp_publish"):
                                try:
                                    info = json.loads(r)
                                    if info.get("public_url") or info.get("entry_url"):
                                        send_evt({"site": info})
                                except (ValueError, AttributeError):
                                    pass
                            elif n in (
                                "run_linux_command", "run_python_code", "process_start", "process_output",
                                "git_clone", "git_commit_and_push", "github_create_pr", "repo_inspect",
                                "run_tests", "lint", "typecheck", "git_diff", "git_revert_change", "repo_verify",
                            ):
                                cmd = args.get("command") or args.get("code") or args.get("repo_url") or args.get("repo_dir") or args.get("path") or n
                                out_txt = r[:6000]
                                try:
                                    parsed = json.loads(r)
                                    if isinstance(parsed, dict) and ("stdout" in parsed or "output" in parsed):
                                        out_txt = (parsed.get("stdout") or parsed.get("output") or "") + (f"\n[stderr]\n{parsed.get('stderr')}" if parsed.get("stderr") else "")
                                except Exception:
                                    pass
                                send_evt({"live_preview": {"tab": "terminal", "status": "done", "title": n, "command": str(cmd), "output": out_txt[:6000]}})
                            elif n in ("write_workspace_file", "read_workspace_file", "apply_patch"):
                                fpath = str(args.get("path") or args.get("file_path") or args.get("repo_dir") or "")
                                content = str(args.get("content") or args.get("new_text") or "") if n == "write_workspace_file" else r[:6000]
                                send_evt({"live_preview": {"tab": "editor", "status": "done", "title": fpath or n, "path": fpath, "content": content[:6000]}})
                            elif n in ("plan_create", "plan_update_step"):
                                send_evt({"plan": target_agent.planner.get_plan()})
                            elif n in ("reflect",):
                                try:
                                    send_evt({"reflection": json.loads(r)})
                                except Exception:
                                    pass
                            elif n in ("browse_url", "browser_open", "browser_click", "browser_fill", "browser_select", "chrome_interact", "chrome_screenshot", "browser_screenshot", "browser_click_xy", "browser_scroll", "web_search", "deep_research"):
                                preview_payload: Dict[str, Any] = {"tab": "browser", "status": "done", "title": n, "url": str(args.get("url") or args.get("query") or args.get("topic") or ""), "text": r[:6000]}
                                try:
                                    _vi_parsed = json.loads(r)
                                    if isinstance(_vi_parsed, dict) and isinstance(_vi_parsed.get("__vision_image__"), dict):
                                        _vi = _vi_parsed["__vision_image__"]
                                        if _vi.get("data"):
                                            preview_payload["image_data_uri"] = f"data:{_vi.get('mime_type', 'image/png')};base64,{_vi['data']}"
                                except Exception:
                                    pass
                                try:
                                    parsed = json.loads(r)
                                    if isinstance(parsed, dict):
                                        if parsed.get("url"):
                                            preview_payload["url"] = parsed["url"]
                                        if parsed.get("title"):
                                            preview_payload["title"] = parsed["title"]
                                        if parsed.get("text"):
                                            preview_payload["text"] = parsed["text"][:6000]
                                        if n == "chrome_screenshot" and parsed.get("path"):
                                            preview_payload["screenshot_url"] = f"/api/files/download?name={urllib.parse.quote(str(parsed['path']))}"
                                except Exception:
                                    pass
                                send_evt({"live_preview": preview_payload})

                        def _status_listener(evt: Any) -> None:
                            et = getattr(evt, "event_type", "")
                            if et == "execution_intro":
                                send_evt({"intro": evt.payload.get("text", "")})
                            elif et == "intro_reset":
                                send_evt({"intro_reset": True})
                            elif et == "llm_response_started":
                                send_evt({"draft_reset": True})
                            elif et == "tool_preparing" and evt.payload.get("phase") == "execute" and getattr(target_agent, "_turn_ui", {}).get("intro"):
                                send_evt({"tool_preparing": {"name": evt.payload.get("name", ""), "call_id": evt.payload.get("call_id", "")}})
                            elif et == "llm_stream_timing":
                                send_evt({"timing": evt.payload})
                            elif et == "turn_completed":
                                # The agent has committed its final answer. Notify the UI
                                # now instead of making it wait for post-turn bookkeeping
                                # and the HTTP handler's final flush.
                                heartbeat_stop.set()
                                send_evt({"done": True, "turn_completed": True, "reply": evt.payload.get("reply", "")})
                                completion_sent.set()
                            elif et == "semantic_cache_hit":
                                send_evt({"status": "Instant semantic cache hit"})
                            elif et in ("conversation_tool_cache_hit", "persistent_tool_cache_hit"):
                                send_evt({"status": f"Cached result: {evt.payload.get('tool', 'tool')}"})
                            elif et == "tiered_model_selected":
                                tier = evt.payload.get("tier", "auto")
                                send_evt({"status": f"Model tier: {tier}"})
                            elif et == "plan_created" or et == "plan_updated" or et == "plan_replanned":
                                send_evt({"plan": evt.payload})
                            elif et == "plan_incomplete":
                                send_evt({"plan_incomplete": evt.payload})
                            elif et == "self_review_started":
                                send_evt({"self_review_started": evt.payload})
                            elif et == "self_review_completed":
                                send_evt({"self_review_completed": evt.payload})
                            elif et == "session_title_updated":
                                send_evt({"session_title": evt.payload.get("title", "")})

                        unsub_status = target_agent.event_bus.subscribe(_status_listener)
                        target_agent.on_tool_call = _handle_tool_call
                        target_agent.on_tool_result = _handle_tool_res
                        target_agent.on_progress_note = lambda txt: send_evt({'progress_note': txt})
                        target_agent.on_intro_token = lambda tok: send_evt({'intro_token': tok})
                        target_agent.on_stream_reset = lambda: send_evt({'draft_reset': True})
                        turn_policy = replace(prev_policy, confirmation_handler=_confirmation_handler)
                        target_agent.policy = turn_policy
                        target_agent.tools.policy = turn_policy
                        before_toks = int(target_agent.telemetry.summary()["total_tokens"])
                        try:
                            reply = target_agent.run_stream(prompt, on_token=send_tok, cancellation=control)
                        finally:
                            target_agent.policy = prev_policy
                            target_agent.tools.policy = prev_tools_policy
                            with pending_confirmations_lock:
                                for cid in turn_pending_ids:
                                    record = pending_confirmations.pop(cid, None)
                                    if isinstance(record, dict):
                                        record["approved"] = False
                                        pending_event = record.get("event")
                                        if pending_event is not None:
                                            try:
                                                pending_event.set()
                                            except Exception:
                                                pass
                            try:
                                unsub_status()
                            except Exception:
                                pass
                            target_agent.on_tool_call = prev_call
                            target_agent.on_tool_result = prev_res
                            target_agent.on_progress_note = prev_note
                            target_agent.on_intro_token = prev_intro_token
                            target_agent.on_stream_reset = prev_stream_reset
                            if hasattr(execution_backend, "on_environment_status"):
                                execution_backend.on_environment_status = prev_environment_status
                            after_toks = int(target_agent.telemetry.summary()["total_tokens"])
                            if user_id and after_toks > before_toks:
                                tenant_manager.account_manager.record_usage(user_id, after_toks - before_toks)
                    if not completion_sent.is_set():
                        send_evt({'done': True, 'reply': reply, 'tenant_id': tenant_id})
                except TurnCancelled:
                    try:
                        send_evt({"cancelled": True, "request_id": control.request_id})
                    except OSError:
                        pass
                except (BrokenPipeError, ConnectionResetError):
                    heartbeat_stop.set()
                    return
                except Exception as exc:
                    print(f"[chat/stream] {type(exc).__name__}: {_safe_err(exc)}", flush=True)
                    err_evt = f"data: {json.dumps({'error': _user_facing_llm_error(exc)}, ensure_ascii=False)}\n\n".encode("utf-8")
                    try:
                        with stream_write_lock:
                            self.wfile.write(err_evt)
                            self.wfile.flush()
                    except OSError:
                        pass
                finally:
                    target_agent.release_turn_control(control)
                    heartbeat_stop.set()
                    if heartbeat_thread is not threading.current_thread():
                        heartbeat_thread.join(timeout=0.2)
                return

            if self.path == "/api/chat":
                if not self._check_user_quota(user_id):
                    return
                if not self._check_budget(tenant_id, target_agent, target_lock, user_id):
                    return
                resume_requested = bool(body.get("resume"))
                resume_session_id = str(body.get("resume_session_id") or "").strip()
                resumed_result: Optional[Dict[str, Any]] = None
                if resume_requested:
                    with target_lock:
                        resumed_result = target_agent.restore_checkpoint_for_resume(resume_session_id)
                    if not resumed_result.get("ok"):
                        err = str(resumed_result.get("error") or "No resumable task found.")
                        status_code = 404 if "no checkpoint" in err.lower() else 409
                        self._send_json(status_code, {"error": err})
                        return
                prompt = str(body.get("message", "")).strip()
                if not prompt and resume_requested:
                    prompt = "أكمل المهمة من حيث توقفت."
                if not prompt:
                    self._send_json(400, {"error": "message is required"})
                    return
                with target_lock:
                    voice_terms = _profile_state_for(target_agent, user_id).get("voice_dictionary") or []
                prompt = apply_voice_dictionary(prompt, voice_terms)
                with target_lock:
                    before_toks = int(target_agent.telemetry.summary()["total_tokens"])
                    reply = target_agent.run(prompt)
                    sid = target_agent.session_id
                    usage = target_agent.telemetry.summary()
                    after_toks = int(usage["total_tokens"])
                if user_id:
                    tenant_manager.account_manager.record_usage(user_id, max(1, after_toks - before_toks))
                payload: Dict[str, Any] = {
                    "reply": reply,
                    "tenant_id": tenant_id,
                    "session_id": sid,
                    "usage": usage,
                }
                if resumed_result is not None:
                    payload["resumed"] = resumed_result
                self._send_json(200, payload)
                return

            if self.path == "/v1/chat/completions":
                if not self._check_user_quota(user_id):
                    return
                if not self._check_budget(tenant_id, target_agent, target_lock, user_id):
                    return
                messages = body.get("messages", [])
                user_prompt = next(
                    (m.get("content", "") for m in reversed(messages) if m.get("role") == "user"),
                    "",
                )
                if not user_prompt:
                    self._send_json(400, {"error": "No user message found"})
                    return
                with target_lock:
                    voice_terms = _profile_state_for(target_agent, user_id).get("voice_dictionary") or []
                user_prompt = apply_voice_dictionary(user_prompt, voice_terms)
                with target_lock:
                    before_toks = int(target_agent.telemetry.summary()["total_tokens"])
                    reply = target_agent.run(user_prompt)
                    sid = target_agent.session_id
                    model_name = target_agent.config.model
                    after_toks = int(target_agent.telemetry.summary()["total_tokens"])
                if user_id:
                    tenant_manager.account_manager.record_usage(user_id, max(1, after_toks - before_toks))
                self._send_json(
                    200,
                    {
                        "id": f"chatcmpl-{sid}",
                        "object": "chat.completion",
                        "created": int(time.time()),
                        "model": model_name,
                        "choices": [
                            {
                                "index": 0,
                                "message": {"role": "assistant", "content": reply},
                                "finish_reason": "stop",
                            }
                        ],
                    },
                )
                return

            self._send_json(404, {"error": f"Unknown endpoint: {self.path}"})

        def log_message(self, format: str, *args: Any) -> None:
            pass

    cron_worker = CronWorker(agent.run_due_cron_jobs, poll_seconds=cron_poll_seconds)
    if enable_cron_worker:
        cron_worker.start()

    orig_shutdown_all = tenant_manager.shutdown_all

    def _shutdown_everything() -> None:
        cron_worker.stop()
        orig_shutdown_all()

    tenant_manager.shutdown_all = _shutdown_everything  # type: ignore[method-assign]

    server = ThreadingHTTPServer((host, port), AgentHTTPHandler)
    server.tenant_manager = tenant_manager  # type: ignore[attr-defined]
    server.cron_worker = cron_worker  # type: ignore[attr-defined]
    server.pending_confirmations = pending_confirmations  # type: ignore[attr-defined]
    server.max_pending_confirmations = max_pending_confirmations  # type: ignore[attr-defined]
    server.max_pending_confirmations_per_tenant = max_pending_confirmations_per_tenant  # type: ignore[attr-defined]
    return server
