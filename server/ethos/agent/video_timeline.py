"""Video Timeline Editor & ffmpeg + TTS Renderer (Phase 8 - v00.08.0)."""

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import json
import threading
import math
from pathlib import Path
import re
import shutil
import struct
import subprocess
from typing import Any, Dict, List, Optional
import uuid
import wave


@dataclass
class VideoTimeline:
    timeline_id: str
    name: str
    width: int = 1280
    height: int = 720
    fps: int = 30
    clips: List[Dict[str, Any]] = field(default_factory=list)
    audio_tracks: List[Dict[str, Any]] = field(default_factory=list)
    subtitles: List[Dict[str, Any]] = field(default_factory=list)
    last_output_file: str = ""
    created_at: str = ""
    updated_at: str = ""


class VideoTimelineManager:
    """Manages multi-clip video timelines, subtitles, TTS/audio tracks, and real ffmpeg rendering."""

    def __init__(self, workspace_dir: Path, data_dir: Path) -> None:
        self.workspace_dir = workspace_dir.resolve()
        self.data_dir = data_dir.resolve()
        self.videos_dir = (self.workspace_dir / "videos").resolve()
        self.store_file = (self.data_dir / "video_timelines.json").resolve()
        self.videos_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.store_file.parent.mkdir(parents=True, exist_ok=True)
        if not self.store_file.exists():
            self.store_file.write_text("[]", encoding="utf-8")

    def _load(self) -> List[VideoTimeline]:
        raw = json.loads(self.store_file.read_text(encoding="utf-8"))
        return [VideoTimeline(**item) for item in raw]

    def _save(self, items: List[VideoTimeline]) -> None:
        self.store_file.write_text(
            json.dumps([asdict(x) for x in items], ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def _safe_ws_file(self, rel_path: str) -> Path:
        target = (self.workspace_dir / (rel_path or "").lstrip("/")).resolve()
        if not target.is_relative_to(self.workspace_dir):
            raise PermissionError("Path traversal outside workspace is not allowed.")
        return target

    def create_timeline(self, name: str, width: int = 1280, height: int = 720, fps: int = 30) -> Dict[str, Any]:
        with self._lock:
            now = datetime.now(timezone.utc).isoformat()
            tl = VideoTimeline(
                timeline_id=uuid.uuid4().hex[:8],
                name=(name or "Untitled Video").strip(),
                width=max(160, min(int(width or 1280), 3840)),
                height=max(120, min(int(height or 720), 2160)),
                fps=max(10, min(int(fps or 30), 60)),
                created_at=now,
                updated_at=now,
            )
            items = self._load()
            items.append(tl)
            self._save(items)
            return asdict(tl)

    def list_timelines(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [asdict(x) for x in self._load()]

    def get_timeline(self, timeline_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            for x in self._load():
                if x.timeline_id == timeline_id:
                    return asdict(x)
            return None

    def delete_timeline(self, timeline_id: str) -> bool:
        with self._lock:
            items = self._load()
            filtered = [x for x in items if x.timeline_id != timeline_id]
            if len(filtered) == len(items):
                return False
            self._save(filtered)
            return True

    def add_clip(
        self,
        timeline_id: str,
        clip_type: str = "color",
        source: str = "",
        duration: float = 3.0,
        color: str = "#0f172a",
        caption: str = "",
    ) -> Optional[Dict[str, Any]]:
        with self._lock:
            items = self._load()
            for tl in items:
                if tl.timeline_id == timeline_id:
                    ctype = (clip_type or "color").strip().lower()
                    if ctype in ("video", "image") and source:
                        self._safe_ws_file(source)
                    clip = {
                        "clip_id": uuid.uuid4().hex[:8],
                        "type": ctype,
                        "source": source.strip(),
                        "duration": max(0.2, min(float(duration or 3.0), 300.0)),
                        "color": (color or "#0f172a").strip(),
                        "caption": str(caption or ""),
                    }
                    tl.clips.append(clip)
                    tl.updated_at = datetime.now(timezone.utc).isoformat()
                    self._save(items)
                    return clip
            return None

    def add_audio_track(
        self,
        timeline_id: str,
        source: str = "",
        tts_text: str = "",
        start_sec: float = 0.0,
        volume: float = 1.0,
    ) -> Optional[Dict[str, Any]]:
        with self._lock:
            items = self._load()
            for tl in items:
                if tl.timeline_id == timeline_id:
                    if source:
                        self._safe_ws_file(source)
                    track = {
                        "track_id": uuid.uuid4().hex[:8],
                        "source": source.strip(),
                        "tts_text": str(tts_text or "").strip(),
                        "start_sec": max(0.0, float(start_sec or 0.0)),
                        "volume": max(0.0, min(float(volume or 1.0), 3.0)),
                    }
                    tl.audio_tracks.append(track)
                    tl.updated_at = datetime.now(timezone.utc).isoformat()
                    self._save(items)
                    return track
            return None

    def add_subtitle(self, timeline_id: str, text: str, start_sec: float = 0.0, end_sec: float = 3.0) -> Optional[Dict[str, Any]]:
        with self._lock:
            items = self._load()
            for tl in items:
                if tl.timeline_id == timeline_id:
                    sub = {
                        "sub_id": uuid.uuid4().hex[:8],
                        "text": str(text or "").strip(),
                        "start_sec": max(0.0, float(start_sec or 0.0)),
                        "end_sec": max(0.2, float(end_sec or 3.0)),
                    }
                    tl.subtitles.append(sub)
                    tl.updated_at = datetime.now(timezone.utc).isoformat()
                    self._save(items)
                    return sub
            return None

    @staticmethod
    def _synthesize_fallback_wav(wav_path: Path, duration_sec: float = 1.5, freq_hz: float = 440.0) -> None:
        sr = 16000
        n_samples = max(1, int(sr * duration_sec))
        with wave.open(str(wav_path), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            frames = bytearray()
            for i in range(n_samples):
                val = int(1200 * math.sin(2.0 * math.pi * freq_hz * (i / sr)))
                frames.extend(struct.pack("<h", val))
            wf.writeframes(bytes(frames))

    def _build_tts_audio(self, text: str, out_wav: Path) -> Path:
        espeak = shutil.which("espeak") or shutil.which("espeak-ng")
        if espeak:
            subprocess.run([espeak, "-w", str(out_wav), text[:500]], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return out_wav
        self._synthesize_fallback_wav(out_wav, duration_sec=max(1.0, min(len(text) * 0.06, 6.0)))
        return out_wav

    def render_timeline(self, timeline_id: str, output_filename: str = "") -> Dict[str, Any]:
        with self._lock:
            tl = self.get_timeline(timeline_id)
            if not tl:
                raise ValueError(f"Timeline '{timeline_id}' not found.")
            clips = tl.get("clips") or []
            if not clips:
                raise ValueError("Timeline has no clips to render.")

            ffmpeg_bin = shutil.which("ffmpeg")
            if not ffmpeg_bin:
                raise RuntimeError("ffmpeg binary is not installed in this environment.")

            safe_base = re.sub(r"[^a-zA-Z0-9_-]", "_", (output_filename or tl["name"] or timeline_id).strip()).strip("_") or timeline_id
            if not safe_base.endswith(".mp4"):
                safe_base += ".mp4"
            out_mp4 = (self.videos_dir / safe_base).resolve()
            if not out_mp4.is_relative_to(self.videos_dir):
                raise PermissionError("Invalid output video path.")

            tmp_dir = (self.videos_dir / f".tmp_{timeline_id}_{uuid.uuid4().hex[:6]}").resolve()
            tmp_dir.mkdir(parents=True, exist_ok=True)
            w, h, fps = int(tl["width"]), int(tl["height"]), int(tl["fps"])
            total_dur = 0.0

            try:
                seg_paths: List[Path] = []
                for idx, clip in enumerate(clips):
                    dur = float(clip.get("duration", 3.0))
                    total_dur += dur
                    seg = tmp_dir / f"seg_{idx:03d}.mp4"
                    ctype = clip.get("type", "color")
                    vf = f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1"
                    if ctype == "image" and clip.get("source"):
                        src_img = self._safe_ws_file(clip["source"])
                        cmd = [
                            ffmpeg_bin, "-y", "-loop", "1", "-i", str(src_img),
                            "-t", f"{dur:.2f}", "-r", str(fps), "-vf", vf,
                            "-c:v", "libx264", "-pix_fmt", "yuv420p", str(seg),
                        ]
                    elif ctype == "video" and clip.get("source"):
                        src_vid = self._safe_ws_file(clip["source"])
                        cmd = [
                            ffmpeg_bin, "-y", "-i", str(src_vid),
                            "-t", f"{dur:.2f}", "-r", str(fps), "-vf", vf,
                            "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(seg),
                        ]
                    else:
                        col = str(clip.get("color", "#0f172a")).lstrip("#")
                        if not re.fullmatch(r"[0-9a-fA-F]{6}", col):
                            col = "0f172a"
                        cmd = [
                            ffmpeg_bin, "-y", "-f", "lavfi",
                            "-i", f"color=c=0x{col}:s={w}x{h}:r={fps}:d={dur:.2f}",
                            "-c:v", "libx264", "-pix_fmt", "yuv420p", str(seg),
                        ]
                    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    seg_paths.append(seg)

                concat_txt = tmp_dir / "concat.txt"
                concat_txt.write_text("\n".join(f"file '{p.as_posix()}'" for p in seg_paths), encoding="utf-8")
                merged_vid = tmp_dir / "merged_video.mp4"
                subprocess.run(
                    [ffmpeg_bin, "-y", "-f", "concat", "-safe", "0", "-i", str(concat_txt), "-c", "copy", str(merged_vid)],
                    check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )

                audio_tracks = tl.get("audio_tracks") or []
                audio_file: Optional[Path] = None
                if audio_tracks:
                    tr = audio_tracks[0]
                    if tr.get("source"):
                        audio_file = self._safe_ws_file(tr["source"])
                    elif tr.get("tts_text"):
                        audio_file = self._build_tts_audio(tr["tts_text"], tmp_dir / "tts_0.wav")

                if audio_file and audio_file.exists():
                    subprocess.run(
                        [
                            ffmpeg_bin, "-y", "-i", str(merged_vid), "-i", str(audio_file),
                            "-c:v", "copy", "-c:a", "aac", "-shortest", str(out_mp4),
                        ],
                        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    )
                else:
                    shutil.move(str(merged_vid), str(out_mp4))
            finally:
                shutil.rmtree(tmp_dir, ignore_errors=True)

            # Save SRT subtitles if present
            srt_rel = ""
            subs = tl.get("subtitles") or []
            if subs:
                srt_path = out_mp4.with_suffix(".srt")
                srt_lines = []
                for i, s in enumerate(subs, 1):
                    srt_lines.append(f"{i}\n00:00:{int(s['start_sec']):02d},000 --> 00:00:{int(s['end_sec']):02d},000\n{s['text']}\n")
                srt_path.write_text("\n".join(srt_lines), encoding="utf-8")
                srt_rel = str(srt_path.relative_to(self.workspace_dir))

            rel_out = str(out_mp4.relative_to(self.workspace_dir))
            items = self._load()
            for item in items:
                if item.timeline_id == timeline_id:
                    item.last_output_file = rel_out
                    item.updated_at = datetime.now(timezone.utc).isoformat()
            self._save(items)

            return {
                "timeline_id": timeline_id,
                "output_file": rel_out,
                "srt_file": srt_rel,
                "duration_sec": round(total_dur, 2),
                "bytes": out_mp4.stat().st_size,
                "ffmpeg_used": True,
            }
