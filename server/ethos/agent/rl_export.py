"""Agentic Trajectory Collector & High-Quality Training/Eval Dataset Exporter + Experience Replay."""

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
from typing import Any, Dict, List, Optional

from .memory import Message


_TOKEN_RE = re.compile(r"[a-zA-Z0-9_\u0600-\u06FF]+")


def _tokens(text: str) -> set[str]:
    out: set[str] = set()
    for tok in _TOKEN_RE.findall(str(text or "").lower()):
        if len(tok) > 2:
            out.add(tok)
            # Light Arabic prefix normalization (ال / و).
            if tok.startswith("ال") and len(tok) > 4:
                out.add(tok[2:])
    return out


def _digest(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


class TrajectoryStore:
    """Captures successful/corrected/failed agent runs and provides experience replay + curated exports."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir.resolve()
        self.traj_dir = self.data_dir / "trajectories"
        self.traj_dir.mkdir(parents=True, exist_ok=True)
        self.sft_path = self.traj_dir / "sft_trajectories.jsonl"
        self.dpo_path = self.traj_dir / "dpo_pairs.jsonl"
        self.failures_path = self.traj_dir / "failure_trajectories.jsonl"

    @staticmethod
    def _clean_messages(messages: List[Message], user_input: str, final_response: str) -> List[Dict[str, Any]]:
        sft_messages = [
            {"role": m.role, "content": m.content}
            for m in messages[-16:]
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
        return sft_messages

    def record_run(
        self,
        user_input: str,
        final_response: str,
        messages: List[Message],
        reflections: List[Dict[str, Any]],
        had_errors: bool = False,
        *,
        metadata: Optional[Dict[str, Any]] = None,
        failure_reason: str = "",
    ) -> None:
        ts = datetime.now(timezone.utc).isoformat()
        meta = dict(metadata or {})
        if had_errors:
            meta.setdefault("had_errors", True)
        if failure_reason:
            meta.setdefault("failure_reason", str(failure_reason)[:200])

        # 1. SFT trajectory (clean conversation leading to accepted answer).
        if final_response and not had_errors and not failure_reason:
            sft_messages = self._clean_messages(messages, user_input, final_response)
            sft_entry = {
                "timestamp": ts,
                "task_id": meta.get("turn_id") or _digest([user_input, final_response])[:12],
                "messages": sft_messages,
                "metadata": meta,
            }
            with self.sft_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(sft_entry, ensure_ascii=False) + "\n")

        # 2. Failure trajectories (for observability, failure analysis and eval sets).
        if had_errors or failure_reason:
            fail_entry = {
                "timestamp": ts,
                "task_id": meta.get("turn_id") or _digest([user_input, final_response, failure_reason])[:12],
                "prompt": user_input,
                "response": final_response,
                "failure_reason": str(failure_reason or meta.get("failure_reason") or "had_tool_errors")[:300],
                "reflections": [
                    {
                        "assessment": r.get("assessment", ""),
                        "thought": str(r.get("thought", ""))[:300],
                    }
                    for r in (reflections or [])[-5:]
                    if isinstance(r, dict)
                ],
                "metadata": meta,
            }
            with self.failures_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(fail_entry, ensure_ascii=False) + "\n")

        # 3. DPO preference pairs when reflection revised or corrected a draft.
        for ref in reflections:
            if ref.get("source") == "auto_critic" and ref.get("assessment") in ("revise", "continue_tools"):
                rejected = str(ref.get("rejected_response", "")).strip()
                if not rejected or rejected == final_response.strip():
                    continue
                dpo_entry = {
                    "timestamp": ts,
                    "task_id": meta.get("turn_id") or _digest([user_input, final_response, rejected])[:12],
                    "prompt": user_input,
                    "chosen": final_response,
                    "rejected": rejected,
                    "rejected_critique": ref.get("thought", ""),
                    "action": ref.get("assessment", ""),
                    "metadata": meta,
                }
                with self.dpo_path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(dpo_entry, ensure_ascii=False) + "\n")

    # ------------------------------------------------------------------
    # Dataset quality & export
    # ------------------------------------------------------------------
    def _read_jsonl(self, path: Path) -> List[Dict[str, Any]]:
        if not path.is_file():
            return []
        out: List[Dict[str, Any]] = []
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
                if isinstance(obj, dict):
                    out.append(obj)
            except ValueError:
                continue
        return out

    def dataset_stats(self) -> Dict[str, Any]:
        sft = self._read_jsonl(self.sft_path)
        dpo = self._read_jsonl(self.dpo_path)
        failures = self._read_jsonl(self.failures_path)
        unique_sft = len({_digest(m.get("messages")) for m in sft})
        with_meta = sum(1 for item in sft if isinstance(item.get("metadata"), dict) and item.get("metadata"))
        return {
            "sft_records": len(sft),
            "sft_unique": unique_sft,
            "sft_with_metadata": with_meta,
            "dpo_records": len(dpo),
            "failure_records": len(failures),
        }

    def export_dataset(self, output_path: Path, format: str = "sft") -> Dict[str, Any]:
        fmt = (format or "sft").lower().strip()
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        source_name = {
            "sft": self.sft_path,
            "dpo": self.dpo_path,
            "failures": self.failures_path,
            "eval": self.sft_path,
            "curated": self.sft_path,
        }.get(fmt, self.sft_path)
        rows = self._read_jsonl(source_name)
        filtered = 0
        seen: set[str] = set()
        exported: List[Dict[str, Any]] = []

        for row in rows:
            if fmt in ("sft", "curated", "eval"):
                msgs = row.get("messages") if isinstance(row.get("messages"), list) else []
                user_msgs = [m for m in msgs if isinstance(m, dict) and m.get("role") == "user" and str(m.get("content") or "").strip()]
                assistant_msgs = [m for m in msgs if isinstance(m, dict) and m.get("role") == "assistant" and str(m.get("content") or "").strip()]
                if not user_msgs or not assistant_msgs:
                    filtered += 1
                    continue
                if fmt == "curated":
                    # Require structured metadata (tool/cost/verification signals) and non-trivial answer.
                    if not row.get("metadata") or len(str(assistant_msgs[-1].get("content") or "")) < 20:
                        filtered += 1
                        continue
                    record = {
                        "task_id": row.get("task_id", ""),
                        "messages": msgs,
                        "metadata": row.get("metadata", {}),
                    }
                elif fmt == "eval":
                    record = {
                        "id": row.get("task_id") or _digest(msgs)[:12],
                        "prompt": str(user_msgs[0].get("content") or ""),
                        "expected": str(assistant_msgs[-1].get("content") or ""),
                        "metadata": row.get("metadata", {}),
                    }
                else:
                    record = {
                        "task_id": row.get("task_id", ""),
                        "messages": msgs,
                        "metadata": row.get("metadata", {}),
                    }
                key = _digest(record.get("messages") or record.get("prompt"))
            elif fmt == "dpo":
                if not str(row.get("prompt") or "").strip() or not str(row.get("chosen") or "").strip() or not str(row.get("rejected") or "").strip():
                    filtered += 1
                    continue
                record = row
                key = _digest([row.get("prompt"), row.get("chosen"), row.get("rejected")])
            elif fmt == "failures":
                if not str(row.get("prompt") or "").strip():
                    filtered += 1
                    continue
                record = row
                key = _digest([row.get("prompt"), row.get("failure_reason")])
            else:
                record = row
                key = _digest(row)
            if key in seen:
                filtered += 1
                continue
            seen.add(key)
            exported.append(record)

        output_path.write_text(
            "\n".join(json.dumps(r, ensure_ascii=False) for r in exported) + ("\n" if exported else ""),
            encoding="utf-8",
        )
        return {
            "status": "exported",
            "format": fmt,
            "records": len(exported),
            "filtered": filtered,
            "quality": {
                "unique_records": len(exported),
                "filtered_invalid_or_duplicate": filtered,
            },
            "path": output_path.name,
        }

    def retrieve_similar_lessons(self, query: str, limit: int = 3) -> List[Dict[str, str]]:
        """Keyword/Arabic-normalized experience replay from solved runs and failure trajectories."""
        q_words = _tokens(query)
        if not q_words:
            return []
        scored: List[tuple[float, Dict[str, str]]] = []
        for line in (self._read_jsonl(self.sft_path) if self.sft_path.is_file() else []):
            msgs = line.get("messages", [])
            if len(msgs) < 2:
                continue
            user_txt = str(msgs[0].get("content", ""))
            ans_txt = str(msgs[-1].get("content", ""))
            user_tokens = _tokens(user_txt)
            overlap = len(q_words & user_tokens)
            if overlap > 0:
                score = overlap / max(1.0, len(q_words) ** 0.5)
                scored.append((score, {
                    "task": user_txt[:160],
                    "solution_hint": ans_txt[:240],
                    "source": "sft",
                }))
        for line in (self._read_jsonl(self.failures_path) if self.failures_path.is_file() else []):
            prompt = str(line.get("prompt", ""))
            reason = str(line.get("failure_reason", ""))
            overlap = len(q_words & _tokens(prompt + " " + reason))
            if overlap > 0:
                score = (overlap / max(1.0, len(q_words) ** 0.5)) * 0.9
                scored.append((score, {
                    "task": prompt[:160],
                    "solution_hint": f"تجنب هذا الفشل: {reason}"[:240],
                    "failure_reason": reason[:160],
                    "source": "failure",
                }))
        scored.sort(key=lambda item: item[0], reverse=True)
        out: List[Dict[str, str]] = []
        seen: set[str] = set()
        for _, item in scored:
            key = item["task"] + "|" + item["solution_hint"]
            if key in seen:
                continue
            seen.add(key)
            out.append(item)
            if len(out) >= max(1, int(limit or 3)):
                break
        return out
