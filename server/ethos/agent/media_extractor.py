"""Universal Multi-Platform Video, Audio & Media Extractor (00.26.0 v)."""

import base64
import html as _html
import os
import ipaddress
import json
import re
import shutil
import socket
import subprocess
import tempfile
import uuid
from typing import Any, Callable, Dict, List, Optional
import urllib.parse
import urllib.request

from .youtube_tool import _ALLOWED_HOSTS as _YT_HOSTS, fetch_youtube_transcript


_META_RE = re.compile(
    r'<meta\s+[^>]*(?:property|name)=["\']([^"\']+)["\'][^>]*content=["\']([^"\']*)["\'][^>]*>|'
    r'<meta\s+[^>]*content=["\']([^"\']*)["\'][^>]*(?:property|name)=["\']([^"\']+)["\'][^>]*>',
    re.IGNORECASE,
)
_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_JSONLD_RE = re.compile(r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', re.IGNORECASE | re.DOTALL)
_TRACK_RE = re.compile(r'<track\s+[^>]*src=["\']([^"\']+)["\'][^>]*>', re.IGNORECASE)
_VTT_TS_RE = re.compile(r"^\d{2}:\d{2}(?::\d{2})?[.,]\d{3}\s*-->\s*\d{2}:\d{2}")


def _validate_public_url(url: str, allow_private_hosts: bool = False) -> str:
    raw = (url or "").strip()
    parsed = urllib.parse.urlparse(raw)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("A valid http:// or https:// URL is required.")
    host = (parsed.hostname or "").lower()
    if host in ("169.254.169.254", "metadata.google.internal", "metadata"):
        raise ValueError("Blocked unsafe cloud metadata endpoint.")
    if not allow_private_hosts:
        if host in ("localhost", "127.0.0.1", "::1"):
            raise ValueError("Blocked private/loopback host.")
        try:
            ip_obj = ipaddress.ip_address(host)
            if ip_obj.is_private or ip_obj.is_loopback or ip_obj.is_link_local or ip_obj.is_reserved:
                raise ValueError("Blocked private/internal IP address.")
        except ValueError as exc:
            if "Blocked" in str(exc):
                raise
            try:
                for info in socket.getaddrinfo(host, None):
                    ip_str = info[4][0]
                    ip_obj = ipaddress.ip_address(ip_str)
                    if ip_obj.is_private or ip_obj.is_loopback or ip_obj.is_link_local or ip_obj.is_reserved:
                        raise ValueError("Blocked private/internal resolved IP address.")
            except socket.gaierror:
                pass
    return raw


def _default_fetch(url: str) -> str:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
            "Accept-Language": "ar,en-US;q=0.9,en;q=0.8",
        },
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return resp.read().decode("utf-8", errors="replace")


def _parse_vtt_or_srt(text: str) -> str:
    lines = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.upper().startswith("WEBVTT") or line.isdigit() or _VTT_TS_RE.match(line):
            continue
        clean = re.sub(r"<[^>]+>", "", line).strip()
        if clean:
            lines.append(_html.unescape(clean))
    return " ".join(lines)[:25000]


def _detect_platform(host: str) -> str:
    h = host.lower()
    for name in ("youtube", "youtu.be", "tiktok", "instagram", "facebook", "fb.watch", "twitter", "x.com", "vimeo", "dailymotion", "twitch", "reddit", "bilibili", "loom", "linkedin", "soundcloud"):
        if name in h:
            return "x" if h.endswith("x.com") else ("youtube" if "youtu" in name else name)
    return h or "web"



def _build_multipart_audio(field_name: str, filename: str, audio_bytes: bytes, mime_type: str, fields: Dict[str, str]) -> tuple[bytes, str]:
    boundary = f"----EthosBoundary{uuid.uuid4().hex}"
    parts: List[bytes] = []
    for k, v in fields.items():
        parts.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode("utf-8"))
    parts.append(
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field_name}\"; filename=\"{filename}\"\r\nContent-Type: {mime_type}\r\n\r\n".encode("utf-8")
        + audio_bytes
        + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def transcribe_audio_bytes(
    audio_bytes: bytes,
    filename: str = "audio.mp3",
    mime_type: str = "audio/mpeg",
    provider: str = "local",
    api_key: str = "",
    base_url: str = "",
    model: str = "",
    language: str = "",
    http_post_fn: Optional[Callable[[str, bytes, Dict[str, str]], str]] = None,
) -> Dict[str, Any]:
    """Transcribes audio bytes using OpenAI/Groq Whisper-compatible API or Gemini Multimodal API."""
    if not audio_bytes:
        raise ValueError("Audio payload is empty.")
    if len(audio_bytes) > 25 * 1024 * 1024:
        raise ValueError("Audio file exceeds 25 MB transcription limit.")
    prov = (provider or "local").strip().lower()
    if prov in ("local", "ethos_local", "self", "offline"):
        from .local_asr import LocalAudioTranscriber
        with tempfile.TemporaryDirectory() as tmp:
            ext = Path(filename).suffix if "Path" in globals() else __import__("pathlib").Path(filename).suffix
            tmp_f = __import__("pathlib").Path(tmp) / f"in{ext or '.mp3'}"
            tmp_f.write_bytes(audio_bytes)
            return LocalAudioTranscriber().transcribe_file(tmp_f, language=language)

    key = (api_key or os.getenv("OPENAI_API_KEY") or os.getenv("GEMINI_API_KEY") or "").strip()
    if not key:
        raise ValueError("API key required for audio transcription (OPENAI_API_KEY or GEMINI_API_KEY).")

    def _post(url: str, body: bytes, hdrs: Dict[str, str]) -> str:
        if http_post_fn is not None:
            return http_post_fn(url, body, hdrs)
        req = urllib.request.Request(url, data=body, headers=hdrs, method="POST")
        with urllib.request.urlopen(req, timeout=45) as resp:
            return resp.read().decode("utf-8", errors="replace")

    if prov == "gemini":
        g_base = (base_url or "https://generativelanguage.googleapis.com/v1beta").rstrip("/")
        g_model = model or "gemini-2.5-flash"
        target = f"{g_base}/models/{g_model}:generateContent?key={urllib.parse.quote(key)}"
        prompt_txt = "Transcribe the spoken words in this audio accurately in its original language. Return only the clean transcript."
        if language:
            prompt_txt = f"Transcribe the spoken words in this audio (preferred language: {language}). Return only the clean transcript."
        payload = json.dumps({
            "contents": [{
                "parts": [
                    {"text": prompt_txt},
                    {"inline_data": {"mime_type": mime_type, "data": base64.b64encode(audio_bytes).decode("ascii")}},
                ]
            }]
        }).encode("utf-8")
        raw = _post(target, payload, {"Content-Type": "application/json"})
        data = json.loads(raw)
        cands = data.get("candidates") or []
        text = ""
        if cands and isinstance(cands[0], dict):
            parts = cands[0].get("content", {}).get("parts", [])
            text = " ".join(str(p.get("text") or "") for p in parts if isinstance(p, dict)).strip()
        return {"ok": True, "engine": "gemini_multimodal", "model": g_model, "text": text}

    # OpenAI / Groq / Whisper-compatible endpoint
    o_base = (base_url or "https://api.openai.com/v1").rstrip("/")
    target = f"{o_base}/audio/transcriptions" if o_base.endswith("/v1") else f"{o_base}/v1/audio/transcriptions"
    w_model = model or "whisper-1"
    fields = {"model": w_model}
    if language:
        fields["language"] = language.split(",")[0].strip()
    mp_body, mp_ctype = _build_multipart_audio("file", filename, audio_bytes, mime_type, fields)
    raw = _post(target, mp_body, {"Authorization": f"Bearer {key}", "Content-Type": mp_ctype})
    parsed = json.loads(raw)
    return {"ok": True, "engine": "whisper_api", "model": w_model, "text": str(parsed.get("text") or "").strip()}


def _acquire_audio_bytes(
    page_url: str,
    video_url: str = "",
    allow_private_hosts: bool = False,
    audio_fetch_fn: Optional[Callable[[str], bytes]] = None,
) -> tuple[bytes, str, str]:
    """Downloads audio via yt-dlp or direct video/audio URL + ffmpeg extraction."""
    if audio_fetch_fn is not None:
        target = video_url or page_url
        return audio_fetch_fn(target), "audio.mp3", "audio/mpeg"

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp) if "Path" in globals() else __import__("pathlib").Path(tmp)
        if shutil.which("yt-dlp"):
            out_tpl = str(tmp_dir / "track.%(ext)s")
            proc = subprocess.run(
                ["yt-dlp", "-x", "--audio-format", "mp3", "--max-filesize", "25M", "-o", out_tpl, page_url],
                capture_output=True,
                text=True,
                timeout=45,
                check=False,
            )
            if proc.returncode == 0:
                mp3s = list(tmp_dir.glob("track.*"))
                if mp3s and mp3s[0].stat().st_size > 0:
                    return mp3s[0].read_bytes(), mp3s[0].name, "audio/mpeg"

        if video_url:
            clean_v = _validate_public_url(video_url, allow_private_hosts=allow_private_hosts)
            req = urllib.request.Request(clean_v, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=25) as resp:
                raw_bytes = resp.read(25 * 1024 * 1024 + 1)
            if len(raw_bytes) > 25 * 1024 * 1024:
                raise ValueError("Remote media exceeds 25 MB limit.")
            ext = urllib.parse.urlparse(clean_v).path.rsplit(".", 1)[-1].lower() if "." in clean_v else "mp4"
            if ext in ("mp3", "wav", "ogg", "m4a"):
                mime = "audio/mpeg" if ext == "mp3" else f"audio/{ext}"
                return raw_bytes, f"media.{ext}", mime
            if shutil.which("ffmpeg"):
                in_file = tmp_dir / f"in.{ext or 'mp4'}"
                out_file = tmp_dir / "out.mp3"
                in_file.write_bytes(raw_bytes)
                subprocess.run(
                    ["ffmpeg", "-y", "-i", str(in_file), "-vn", "-ac", "1", "-b:a", "64k", str(out_file)],
                    capture_output=True,
                    timeout=30,
                    check=False,
                )
                if out_file.is_file() and out_file.stat().st_size > 0:
                    return out_file.read_bytes(), "out.mp3", "audio/mpeg"
            return raw_bytes, f"media.{ext or 'mp4'}", "video/mp4"
    raise ValueError("No downloadable audio stream found for transcription.")


def extract_universal_media(
    url: str,
    preferred_languages: str = "ar,en",
    fetch_fn: Optional[Callable[[str], str]] = None,
    allow_private_hosts: bool = False,
    use_ytdlp: bool = True,
    transcribe_audio_if_missing: bool = False,
    transcription_provider: str = "local",
    transcription_api_key: str = "",
    transcription_base_url: str = "",
    transcription_model: str = "",
    audio_fetch_fn: Optional[Callable[[str], bytes]] = None,
    http_post_fn: Optional[Callable[[str, bytes, Dict[str, str]], str]] = None,
) -> Dict[str, Any]:
    """Extracts metadata, video/audio URLs, and transcripts from any platform URL."""
    clean_url = _validate_public_url(url, allow_private_hosts=allow_private_hosts)
    parsed = urllib.parse.urlparse(clean_url)
    host = (parsed.hostname or "").lower()

    # 1. Fast-path for YouTube (rich timestamped transcript + metadata)
    if host in _YT_HOSTS:
        yt_res = fetch_youtube_transcript(clean_url, preferred_languages=preferred_languages, fetch_fn=fetch_fn)
        yt_res["platform"] = "youtube"
        yt_res["extractor"] = "youtube_native"
        return yt_res

    # 2. Try yt-dlp if available on system (supports 1000+ platforms: TikTok, IG, X, Vimeo, etc.)
    if use_ytdlp and fetch_fn is None and shutil.which("yt-dlp"):
        try:
            proc = subprocess.run(
                ["yt-dlp", "--dump-single-json", "--skip-download", "--no-warnings", clean_url],
                capture_output=True,
                text=True,
                timeout=25,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                info = json.loads(proc.stdout)
                return {
                    "ok": True,
                    "platform": str(info.get("extractor_key") or _detect_platform(host)).lower(),
                    "extractor": "yt-dlp",
                    "url": clean_url,
                    "title": str(info.get("title") or ""),
                    "author": str(info.get("uploader") or info.get("channel") or ""),
                    "duration_seconds": int(info.get("duration") or 0),
                    "description": str(info.get("description") or "")[:2000],
                    "tags": list(info.get("tags") or [])[:15],
                    "thumbnail": str(info.get("thumbnail") or ""),
                    "full_text": str(info.get("description") or "")[:2000],
                }
        except Exception:
            pass

    # 3. Universal HTML OpenGraph + JSON-LD + WebVTT/SRT Track Extractor
    fetcher = fetch_fn or _default_fetch
    html_text = fetcher(clean_url)

    meta: Dict[str, str] = {}
    for m in _META_RE.finditer(html_text):
        k = (m.group(1) or m.group(4) or "").strip().lower()
        v = _html.unescape((m.group(2) or m.group(3) or "").strip())
        if k and v and k not in meta:
            meta[k] = v

    title_m = _TITLE_RE.search(html_text)
    page_title = _html.unescape(" ".join(title_m.group(1).split())) if title_m else ""

    ld_title = ""
    ld_desc = ""
    ld_author = ""
    ld_transcript = ""
    ld_video_url = ""
    for jm in _JSONLD_RE.finditer(html_text):
        try:
            obj = json.loads(jm.group(1).strip())
            items = obj if isinstance(obj, list) else [obj]
            for it in items:
                if not isinstance(it, dict):
                    continue
                ld_title = ld_title or str(it.get("name") or it.get("headline") or "")
                ld_desc = ld_desc or str(it.get("description") or "")
                ld_transcript = ld_transcript or str(it.get("transcript") or "")
                ld_video_url = ld_video_url or str(it.get("contentUrl") or it.get("embedUrl") or "")
                auth = it.get("author")
                if isinstance(auth, dict):
                    ld_author = ld_author or str(auth.get("name") or "")
                elif isinstance(auth, str):
                    ld_author = ld_author or auth
        except Exception:
            pass

    caption_text = ld_transcript
    if not caption_text:
        for tm in _TRACK_RE.finditer(html_text):
            track_src = urllib.parse.urljoin(clean_url, tm.group(1).strip())
            try:
                _validate_public_url(track_src, allow_private_hosts=allow_private_hosts)
                vtt_raw = fetcher(track_src)
                parsed_vtt = _parse_vtt_or_srt(vtt_raw)
                if parsed_vtt:
                    caption_text = parsed_vtt
                    break
            except Exception:
                continue

    final_title = meta.get("og:title") or meta.get("twitter:title") or ld_title or page_title
    final_desc = meta.get("og:description") or meta.get("twitter:description") or meta.get("description") or ld_desc
    final_video = meta.get("og:video:secure_url") or meta.get("og:video") or meta.get("og:video:url") or ld_video_url

    result = {
        "ok": True,
        "platform": _detect_platform(host),
        "extractor": "universal_html",
        "url": clean_url,
        "title": final_title,
        "author": meta.get("author") or ld_author or meta.get("og:site_name") or "",
        "description": final_desc[:2500],
        "video_url": final_video,
        "thumbnail": meta.get("og:image") or meta.get("twitter:image") or "",
        "transcript": caption_text[:25000],
        "full_text": (caption_text or final_desc)[:25000],
        "audio_transcribed": False,
    }
    if transcribe_audio_if_missing and not result["transcript"]:
        try:
            a_bytes, a_name, a_mime = _acquire_audio_bytes(
                clean_url,
                video_url=final_video,
                allow_private_hosts=allow_private_hosts,
                audio_fetch_fn=audio_fetch_fn,
            )
            tr = transcribe_audio_bytes(
                a_bytes,
                filename=a_name,
                mime_type=a_mime,
                provider=transcription_provider,
                api_key=transcription_api_key,
                base_url=transcription_base_url,
                model=transcription_model,
                language=preferred_languages,
                http_post_fn=http_post_fn,
            )
            if tr.get("text"):
                result["transcript"] = tr["text"][:25000]
                result["full_text"] = tr["text"][:25000]
                result["audio_transcribed"] = True
                result["transcription_engine"] = tr.get("engine", "")
        except Exception as exc:
            result["transcription_note"] = str(exc)
    return result
