"""YouTube Video Metadata & Transcript Extractor Tool (00.25.0 v)."""

import html as _html
import json
import re
from typing import Any, Callable, Dict, List, Optional
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET


_YT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_ALLOWED_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "youtu.be",
    "www.youtu.be",
    "music.youtube.com",
}


def extract_youtube_video_id(url_or_id: str) -> str:
    raw = (url_or_id or "").strip()
    if not raw:
        raise ValueError("YouTube URL or video ID is required.")
    if _YT_ID_RE.match(raw):
        return raw
    parsed = urllib.parse.urlparse(raw)
    if parsed.scheme not in ("http", "https"):
        raise ValueError("Invalid YouTube URL scheme.")
    host = (parsed.hostname or "").lower()
    if host not in _ALLOWED_HOSTS:
        raise ValueError(f"Unsupported YouTube host: {host}")
    if host in ("youtu.be", "www.youtu.be"):
        vid = parsed.path.strip("/").split("/", 1)[0]
        if _YT_ID_RE.match(vid):
            return vid
    qs = urllib.parse.parse_qs(parsed.query)
    if "v" in qs and qs["v"] and _YT_ID_RE.match(qs["v"][0]):
        return qs["v"][0]
    for prefix in ("/shorts/", "/embed/", "/live/", "/v/"):
        if parsed.path.startswith(prefix):
            vid = parsed.path[len(prefix):].split("/", 1)[0]
            if _YT_ID_RE.match(vid):
                return vid
    raise ValueError("Could not extract a valid 11-character YouTube video ID.")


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


def _extract_player_response(watch_html: str) -> Dict[str, Any]:
    marker = "ytInitialPlayerResponse"
    idx = watch_html.find(marker)
    if idx == -1:
        return {}
    brace_start = watch_html.find("{", idx)
    if brace_start == -1:
        return {}
    depth = 0
    in_str = False
    esc = False
    for i in range(brace_start, min(len(watch_html), brace_start + 1_500_000)):
        ch = watch_html[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
        else:
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(watch_html[brace_start : i + 1])
                    except Exception:
                        return {}
    return {}


def _format_ts(seconds: float) -> str:
    total = max(0, int(seconds))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"{h:02d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def _parse_timedtext_xml(xml_text: str) -> List[Dict[str, Any]]:
    segments: List[Dict[str, Any]] = []
    root = ET.fromstring(xml_text)
    for node in root.findall(".//text"):
        start = float(node.attrib.get("start", "0") or 0)
        dur = float(node.attrib.get("dur", "0") or 0)
        raw_text = "".join(node.itertext())
        clean = " ".join(_html.unescape(raw_text).split())
        if clean:
            segments.append({
                "start": round(start, 2),
                "duration": round(dur, 2),
                "timestamp": _format_ts(start),
                "text": clean,
            })
    return segments


def fetch_youtube_transcript(
    url_or_id: str,
    preferred_languages: str = "ar,en",
    fetch_fn: Optional[Callable[[str], str]] = None,
) -> Dict[str, Any]:
    """Fetches video metadata and transcript segments from a YouTube video."""
    vid = extract_youtube_video_id(url_or_id)
    fetcher = fetch_fn or _default_fetch
    watch_url = f"https://www.youtube.com/watch?v={vid}"
    watch_html = fetcher(watch_url)
    player = _extract_player_response(watch_html)

    vd = player.get("videoDetails") if isinstance(player, dict) else {}
    vd = vd if isinstance(vd, dict) else {}
    title = str(vd.get("title") or "")
    author = str(vd.get("author") or "")
    duration_seconds = int(vd.get("lengthSeconds") or 0)
    description = str(vd.get("shortDescription") or "")[:1200]

    tracks = (
        player.get("captions", {})
        .get("playerCaptionsTracklistRenderer", {})
        .get("captionTracks", [])
        if isinstance(player, dict)
        else []
    )

    prefs = [p.strip().lower() for p in preferred_languages.split(",") if p.strip()]
    chosen_track = None
    if isinstance(tracks, list) and tracks:
        for pref in prefs:
            for tr in tracks:
                lc = str(tr.get("languageCode") or "").lower()
                if lc == pref or lc.startswith(pref + "-"):
                    chosen_track = tr
                    break
            if chosen_track:
                break
        if not chosen_track:
            chosen_track = tracks[0]

    segments: List[Dict[str, Any]] = []
    chosen_lang = ""
    if chosen_track and chosen_track.get("baseUrl"):
        track_url = str(chosen_track["baseUrl"])
        tp = urllib.parse.urlparse(track_url)
        thost = (tp.hostname or "").lower()
        if tp.scheme != "https" or not (thost in _ALLOWED_HOSTS or thost.endswith(".youtube.com") or thost.endswith(".google.com")):
            raise ValueError(f"Blocked unsafe caption track host: {thost}")
        chosen_lang = str(chosen_track.get("languageCode") or "")
        xml_body = fetcher(track_url)
        segments = _parse_timedtext_xml(xml_body)

    timestamped_lines = [f"[{s['timestamp']}] {s['text']}" for s in segments]
    full_text = " ".join(s["text"] for s in segments)
    return {
        "ok": True,
        "video_id": vid,
        "url": watch_url,
        "title": title,
        "author": author,
        "duration_seconds": duration_seconds,
        "description": description,
        "language": chosen_lang,
        "segments_count": len(segments),
        "timestamped_transcript": "\n".join(timestamped_lines)[:25000],
        "full_text": full_text[:25000],
    }
