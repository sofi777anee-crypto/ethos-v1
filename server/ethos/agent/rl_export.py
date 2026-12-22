"""Agentic Trajectory Collector & Fine-Tuning (SFT / DPO) Exporter + Experience Replay."""

from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from .memory import Message


class TrajectoryStore:
    """Captures successful/corrected agent runs as SFT & DPO datasets and provides experience replay."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir.resolve()
        self.traj_dir = self.data_dir / "trajectories"
        self.traj_dir.mkdir(parents=True, exist_ok=True)
        self.sft_path = self.traj_dir / "sft_trajectories.jsonl"
        self.dpo_path = self.traj_dir / "dpo_pairs.jsonl"

    def record_run(
        self,
        user_input: str,
        final_response: str,
        messages: List[Message],
        reflections: List[Dict[str, Any]],
        had_errors: bool = False,
    ) -> None:
        ts = datetime.now(timezone.utc).isoformat()
        # 1. SFT trajectory (clean conversation leading to accepted answer)
        if final_response and not had_errors:
            sft_messages = [
                {"role": m.role, "content": m.content}
                for m in messages[-12:]
                if m.role in ("user", "assistant") and m.content
            ]
            if user_input.strip():
                user_idx = next((i for i, m in enumerate(sft_messages) if m["role"] == "user"), None)
                if user_idx is None:
                    sft_messages.insert(0, {"role": "user", "content": user_input})
                else:
                    sft_messages[user_idx]["content"] = user_input
            assistant_idx = next((i for i in range(len(sft_messages) - 1, -1, -1) if sft_messages[i]["role"] == "assistant"), None)
            if assistant_idx is None:
                sft_messages.append({"role": "assistant", "content": final_response})
            else:
                sft_messages[assistant_idx]["content"] = final_response
            sft_entry = {
                "timestamp": ts,
                "messages": sft_messages,
            }
            with self.sft_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(sft_entry, ensure_ascii=False) + "\n")

        # 2. DPO preference pairs when reflection revised or corrected a draft
        for ref in reflections:
            if ref.get("source") == "auto_critic" and ref.get("assessment") in ("revise", "continue_tools"):
                rejected = str(ref.get("rejected_response", "")).strip()
                if not rejected or rejected == final_response.strip():
                    continue
                dpo_entry = {
                    "timestamp": ts,
                    "prompt": user_input,
                    "chosen": final_response,
                    "rejected": rejected,
                    "rejected_critique": ref.get("thought", ""),
                    "action": ref.get("assessment", ""),
                }
                with self.dpo_path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(dpo_entry, ensure_ascii=False) + "\n")

    def export_dataset(self, output_path: Path, format: str = "sft") -> Dict[str, Any]:
        fmt = (format or "sft").lower().strip()
        src = self.dpo_path if fmt == "dpo" else self.sft_path
        output_path.parent.mkdir(parents=True, exist_ok=True)
        if not src.is_file():
            output_path.write_text("", encoding="utf-8")
            return {"status": "exported", "format": fmt, "records": 0, "path": output_path.name}
        lines = [l for l in src.read_text(encoding="utf-8").splitlines() if l.strip()]
        output_path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
        return {"status": "exported", "format": fmt, "records": len(lines), "path": output_path.name}

    def retrieve_similar_lessons(self, query: str, limit: int = 3) -> List[Dict[str, str]]:
        """Lightweight keyword-overlap experience replay from past SFT trajectories."""
        if not self.sft_path.is_file():
            return []
        q_words = {w.lower() for w in query.split() if len(w) > 2}
        if not q_words:
            return []
        scored: List[tuple[int, Dict[str, str]]] = []
        for line in self.sft_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
                msgs = obj.get("messages", [])
                if len(msgs) < 2:
                    continue
                user_txt = str(msgs[0].get("content", ""))
                ans_txt = str(msgs[-1].get("content", ""))
                overlap = len(q_words & {w.lower() for w in user_txt.split()})
                if overlap > 0:
                    scored.append((overlap, {"task": user_txt[:160], "solution_hint": ans_txt[:240]}))
            except Exception:
                continue
        scored.sort(key=lambda x: x[0], reverse=True)
        return [item for _, item in scored[:limit]]
