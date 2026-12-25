"""Automated Agent Evaluation & Regression Harness (multi-step tasks, history, baselines, JSON/HTML reports, CLI).

Usage (from ``server/ethos``):
    python -m agent.eval_harness --suite default --output-dir .eval_results
    python -m agent.eval_harness --suite default --baseline eval_baselines/default.json
    python -m agent.eval_harness --suite default --baseline eval_baselines/default.json --update-baseline

The harness measures correctness/accuracy, latency, token usage/cost and tool
usage for each task, persists every run in a history folder, compares the run
against a saved baseline and exits non-zero (default) when a regression is
detected.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from datetime import datetime, timezone
import html as _html
import json
import os
from pathlib import Path
import time
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Union
import uuid


@dataclass
class EvalTask:
    """A single benchmark task. ``fn`` may return a bool or a dict with passed/score/details."""

    name: str
    fn: Callable[[], Any]
    weight: float = 1.0
    category: str = "general"
    max_latency_ms: Optional[float] = None
    max_cost_usd: Optional[float] = None
    max_tool_calls: Optional[int] = None
    agent: Any = None
    teardown: Optional[Callable[[], None]] = None


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _json_safe(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    return str(value)


def _telemetry_snapshot(agent: Any) -> Optional[Dict[str, Any]]:
    telemetry = getattr(agent, "telemetry", None) if agent is not None else None
    if telemetry is None:
        return None
    return {
        "llm_calls": int(getattr(telemetry, "llm_calls", 0) or 0),
        "tool_calls": int(getattr(telemetry, "tool_calls", 0) or 0),
        "tool_errors": int(getattr(telemetry, "tool_errors", 0) or 0),
        "input_tokens": int(getattr(telemetry, "actual_input_tokens", 0) or 0),
        "output_tokens": int(getattr(telemetry, "actual_output_tokens", 0) or 0),
        "estimated_cost_usd": float(getattr(telemetry, "estimated_cost_usd", 0.0) or 0.0),
        "tools_breakdown": dict(getattr(telemetry, "tools_breakdown", {}) or {}),
    }


def _telemetry_delta(before: Optional[Dict[str, Any]], after: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not before or not after:
        return {
            "llm_calls": 0,
            "tool_calls": 0,
            "tool_errors": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "cost_usd": 0.0,
            "tools_used": {},
        }
    tools_used: Dict[str, int] = {}
    b_tools = before.get("tools_breakdown") or {}
    a_tools = after.get("tools_breakdown") or {}
    for name in sorted(set(b_tools) | set(a_tools)):
        delta = int(a_tools.get(name, 0)) - int(b_tools.get(name, 0))
        if delta:
            tools_used[name] = delta
    return {
        "llm_calls": max(0, int(after.get("llm_calls", 0)) - int(before.get("llm_calls", 0))),
        "tool_calls": max(0, int(after.get("tool_calls", 0)) - int(before.get("tool_calls", 0))),
        "tool_errors": max(0, int(after.get("tool_errors", 0)) - int(before.get("tool_errors", 0))),
        "input_tokens": max(0, int(after.get("input_tokens", 0)) - int(before.get("input_tokens", 0))),
        "output_tokens": max(0, int(after.get("output_tokens", 0)) - int(before.get("output_tokens", 0))),
        "cost_usd": round(max(0.0, float(after.get("estimated_cost_usd", 0.0)) - float(before.get("estimated_cost_usd", 0.0))), 8),
        "tools_used": tools_used,
    }


def _normalise_task(raw: Union[EvalTask, Dict[str, Any]]) -> EvalTask:
    # Duck-type dataclass-like tasks (also covers ``python -m`` where the
    # module is loaded both as __main__ and as agent.eval_harness).
    if not isinstance(raw, dict) and hasattr(raw, "fn") and hasattr(raw, "name"):
        fn = raw.fn
        if not callable(fn):
            raise ValueError(f"Task {getattr(raw, 'name', '')!r} fn must be callable")
        return EvalTask(
            name=str(raw.name or getattr(fn, "__name__", "unnamed_task")),
            fn=fn,
            weight=float(getattr(raw, "weight", 1.0) or 1.0),
            category=str(getattr(raw, "category", "general") or "general"),
            max_latency_ms=getattr(raw, "max_latency_ms", None),
            max_cost_usd=getattr(raw, "max_cost_usd", None),
            max_tool_calls=getattr(raw, "max_tool_calls", None),
            agent=getattr(raw, "agent", None),
            teardown=getattr(raw, "teardown", None),
        )
    if not isinstance(raw, dict) or "fn" not in raw:
        raise ValueError("Each eval task must be a dict with at least name and fn")
    fn = raw["fn"]
    if not callable(fn):
        raise ValueError(f"Task {raw.get('name')!r} fn must be callable")
    return EvalTask(
        name=str(raw.get("name") or getattr(fn, "__name__", "unnamed_task")),
        fn=fn,
        weight=float(raw.get("weight", 1.0) or 1.0),
        category=str(raw.get("category") or "general"),
        max_latency_ms=raw.get("max_latency_ms"),
        max_cost_usd=raw.get("max_cost_usd"),
        max_tool_calls=raw.get("max_tool_calls"),
        agent=raw.get("agent"),
        teardown=raw.get("teardown"),
    )


def _normalise_outcome(raw: Any) -> Dict[str, Any]:
    if isinstance(raw, dict):
        passed = bool(raw.get("passed", raw.get("ok", True)))
        score_raw = raw.get("score")
        if isinstance(score_raw, (int, float)) and not isinstance(score_raw, bool):
            score = float(score_raw)
        else:
            score = 1.0 if passed else 0.0
        details = raw.get("details", raw.get("message", ""))
        if details is None:
            details = ""
        if not isinstance(details, str):
            try:
                details = json.dumps(_json_safe(details), ensure_ascii=False)
            except Exception:
                details = str(details)
        return {
            "passed": passed,
            "score": max(0.0, min(1.0, score)),
            "details": details,
        }
    passed = bool(raw)
    return {"passed": passed, "score": 1.0 if passed else 0.0, "details": ""}


def load_baseline(path: Union[str, Path]) -> Dict[str, Any]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Baseline file must contain a JSON object")
    return data


def save_baseline(report: Dict[str, Any], path: Union[str, Path]) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema": "ethos_eval_baseline_v1",
        "suite": report.get("suite", ""),
        "saved_at": _now_iso(),
        "accuracy_pct": report.get("accuracy_pct", 0.0),
        "pass_rate_pct": report.get("pass_rate_pct", 0.0),
        "passed": report.get("passed", 0),
        "total": report.get("total", 0),
        "avg_latency_ms": report.get("avg_latency_ms", 0.0),
        "total_cost_usd": report.get("total_cost_usd", 0.0),
        "total_tool_calls": report.get("total_tool_calls", 0),
        "results": [
            {
                "name": r.get("name"),
                "category": r.get("category", ""),
                "passed": r.get("passed"),
                "score": r.get("score"),
                "weight": r.get("weight", 1.0),
            }
            for r in report.get("results", [])
        ],
    }
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(target)
    return target


def compare_to_baseline(
    report: Dict[str, Any],
    baseline: Dict[str, Any],
    *,
    accuracy_tolerance_pct: float = 0.0,
    latency_tolerance_pct: float = 500.0,
    cost_tolerance_pct: float = 500.0,
) -> Dict[str, Any]:
    """Compares ``report`` against a baseline and classifies correctness/performance regressions."""
    base_tasks = {str(r.get("name")): r for r in baseline.get("results", []) if isinstance(r, dict) and r.get("name")}
    cur_tasks = {str(r.get("name")): r for r in report.get("results", []) if isinstance(r, dict) and r.get("name")}
    regressions: List[Dict[str, Any]] = []
    performance_regressions: List[Dict[str, Any]] = []

    for name, b in base_tasks.items():
        if name not in cur_tasks:
            continue
        c = cur_tasks[name]
        b_passed = bool(b.get("passed"))
        c_passed = bool(c.get("passed"))
        b_score = float(b.get("score", 1.0 if b_passed else 0.0) or 0.0)
        c_score = float(c.get("score", 1.0 if c_passed else 0.0) or 0.0)
        if (b_passed and not c_passed) or (c_score + max(0.0, accuracy_tolerance_pct) / 100.0 < b_score - 1e-9):
            regressions.append({
                "type": "task",
                "task": name,
                "message": (
                    f"المهمة {name!r} تراجعت: passed {b_passed}->{c_passed}، "
                    f"score {b_score:.3f}->{c_score:.3f}"
                ),
                "baseline_passed": b_passed,
                "current_passed": c_passed,
                "baseline_score": b_score,
                "current_score": c_score,
            })

    b_acc = float(baseline.get("accuracy_pct", 0.0) or 0.0)
    c_acc = float(report.get("accuracy_pct", 0.0) or 0.0)
    acc_drop = round(b_acc - c_acc, 4)
    if acc_drop > max(0.0, accuracy_tolerance_pct) + 1e-9:
        regressions.append({
            "type": "accuracy",
            "message": f"متوسط الدقة انخفض من {b_acc:.2f}% إلى {c_acc:.2f}% (تراجع {acc_drop:.2f}%)",
            "baseline_accuracy_pct": b_acc,
            "current_accuracy_pct": c_acc,
            "drop_pct": acc_drop,
        })

    b_lat = float(baseline.get("avg_latency_ms", 0.0) or 0.0)
    c_lat = float(report.get("avg_latency_ms", 0.0) or 0.0)
    if b_lat > 0.0 and latency_tolerance_pct is not None:
        allowed_lat = b_lat * (1.0 + max(0.0, float(latency_tolerance_pct)) / 100.0)
        if c_lat > allowed_lat:
            performance_regressions.append({
                "type": "latency",
                "message": f"متوسط زمن التنفيذ ارتفع من {b_lat:.2f}ms إلى {c_lat:.2f}ms (الحد المسموح {allowed_lat:.2f}ms)",
                "baseline_avg_latency_ms": b_lat,
                "current_avg_latency_ms": c_lat,
            })

    b_cost = float(baseline.get("total_cost_usd", 0.0) or 0.0)
    c_cost = float(report.get("total_cost_usd", 0.0) or 0.0)
    if b_cost > 1e-9 and cost_tolerance_pct is not None:
        allowed_cost = b_cost * (1.0 + max(0.0, float(cost_tolerance_pct)) / 100.0)
        if c_cost > allowed_cost:
            performance_regressions.append({
                "type": "cost",
                "message": f"إجمالي التكلفة ارتفع من ${b_cost:.6f} إلى ${c_cost:.6f} (الحد المسموح ${allowed_cost:.6f})",
                "baseline_total_cost_usd": b_cost,
                "current_total_cost_usd": c_cost,
            })

    added_tasks = sorted(name for name in cur_tasks if name not in base_tasks)
    missing_tasks = sorted(name for name in base_tasks if name not in cur_tasks)
    return {
        "compared": True,
        "baseline_accuracy_pct": b_acc,
        "current_accuracy_pct": c_acc,
        "accuracy_delta_pct": round(c_acc - b_acc, 4),
        "baseline_avg_latency_ms": b_lat,
        "current_avg_latency_ms": c_lat,
        "latency_delta_pct": round(((c_lat - b_lat) / b_lat * 100.0) if b_lat > 0 else 0.0, 2),
        "baseline_total_cost_usd": b_cost,
        "current_total_cost_usd": c_cost,
        "regressions": regressions,
        "performance_regressions": performance_regressions,
        "regressed": bool(regressions or performance_regressions),
        "added_tasks": added_tasks,
        "missing_tasks": missing_tasks,
        "tolerances": {
            "accuracy_tolerance_pct": accuracy_tolerance_pct,
            "latency_tolerance_pct": latency_tolerance_pct,
            "cost_tolerance_pct": cost_tolerance_pct,
        },
    }


class AgentEvalHarness:
    """Runs benchmark tasks against a GeneralAIAgent instance to measure accuracy, latency, cost and tool usage."""

    def __init__(
        self,
        results_dir: Optional[Union[str, Path]] = None,
        *,
        baseline_path: Optional[Union[str, Path]] = None,
        accuracy_tolerance_pct: float = 0.0,
        latency_tolerance_pct: float = 500.0,
        cost_tolerance_pct: float = 500.0,
        min_accuracy_pct: float = 100.0,
        fail_on_regression: bool = True,
    ) -> None:
        self.results_dir = Path(results_dir) if results_dir else None
        self.baseline_path = Path(baseline_path) if baseline_path else None
        self.accuracy_tolerance_pct = float(accuracy_tolerance_pct)
        self.latency_tolerance_pct = float(latency_tolerance_pct)
        self.cost_tolerance_pct = float(cost_tolerance_pct)
        self.min_accuracy_pct = float(min_accuracy_pct)
        self.fail_on_regression = bool(fail_on_regression)

    def _new_run_id(self) -> str:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
        return f"{stamp}-{uuid.uuid4().hex[:6]}"

    def run_suite(
        self,
        tasks: Sequence[Union[EvalTask, Dict[str, Any]]],
        *,
        agent: Any = None,
        suite_name: str = "default",
        baseline: Optional[Union[Dict[str, Any], str, Path]] = None,
        save: bool = True,
    ) -> Dict[str, Any]:
        normalised = [_normalise_task(t) for t in tasks]
        names = [t.name for t in normalised]
        if len(set(names)) != len(names):
            raise ValueError(f"Duplicate eval task names: {names}")
        results: List[Dict[str, Any]] = []
        total_latency = 0.0
        weighted_score = 0.0
        total_weight = 0.0
        passed_count = 0
        for task in normalised:
            task_agent = task.agent if task.agent is not None else agent
            before = _telemetry_snapshot(task_agent)
            t0 = time.perf_counter()
            raw_result: Any = None
            error = ""
            try:
                raw_result = task.fn()
            except Exception as exc:  # noqa: BLE001 - benchmark must capture task failures
                error = f"{type(exc).__name__}: {exc}"
            finally:
                try:
                    if task.teardown is not None:
                        task.teardown()
                except Exception:
                    pass
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            after = _telemetry_snapshot(task_agent)
            usage = _telemetry_delta(before, after)
            outcome = _normalise_outcome(False if error else raw_result)
            passed = bool(outcome["passed"]) and not error
            score = float(outcome["score"]) if not error else 0.0
            threshold_failures: List[str] = []
            if task.max_latency_ms is not None and latency_ms > float(task.max_latency_ms):
                passed = False
                threshold_failures.append(f"latency_ms {latency_ms} > {task.max_latency_ms}")
            if task.max_cost_usd is not None and usage["cost_usd"] > float(task.max_cost_usd):
                passed = False
                threshold_failures.append(f"cost_usd {usage['cost_usd']} > {task.max_cost_usd}")
            if task.max_tool_calls is not None and usage["tool_calls"] > int(task.max_tool_calls):
                passed = False
                threshold_failures.append(f"tool_calls {usage['tool_calls']} > {task.max_tool_calls}")
            if threshold_failures:
                score = 0.0
            weight = max(0.0, float(task.weight))
            weighted_score += score * weight
            total_weight += weight
            total_latency += latency_ms
            if passed:
                passed_count += 1
            results.append({
                "name": task.name,
                "category": task.category,
                "weight": weight,
                "passed": passed,
                "score": round(score, 4),
                "latency_ms": latency_ms,
                "cost_usd": usage["cost_usd"],
                "tool_calls": usage["tool_calls"],
                "tool_errors": usage["tool_errors"],
                "llm_calls": usage["llm_calls"],
                "input_tokens": usage["input_tokens"],
                "output_tokens": usage["output_tokens"],
                "tools_used": usage["tools_used"],
                "details": outcome["details"],
                "error": error,
                "threshold_failures": threshold_failures,
            })

        total = len(normalised)
        accuracy_pct = round((weighted_score / total_weight) * 100.0, 2) if total_weight > 0 else 100.0
        pass_rate_pct = round((passed_count / total) * 100.0, 2) if total else 100.0
        total_cost = round(sum(r["cost_usd"] for r in results), 8)
        total_tools = sum(r["tool_calls"] for r in results)
        total_tool_errors = sum(r["tool_errors"] for r in results)
        tools_breakdown: Dict[str, int] = {}
        for r in results:
            for tool_name, count in (r.get("tools_used") or {}).items():
                tools_breakdown[tool_name] = tools_breakdown.get(tool_name, 0) + int(count)
        tasks_ok = (passed_count == total) and (accuracy_pct + 1e-9 >= self.min_accuracy_pct)
        report: Dict[str, Any] = {
            "schema": "ethos_eval_report_v1",
            "suite": str(suite_name),
            "run_id": self._new_run_id(),
            "timestamp": _now_iso(),
            "ok": tasks_ok,
            "tasks_ok": tasks_ok,
            "passed": passed_count,
            "total": total,
            "accuracy_pct": accuracy_pct,
            "pass_rate_pct": pass_rate_pct,
            "avg_latency_ms": round(total_latency / total, 2) if total else 0.0,
            "total_latency_ms": round(total_latency, 2),
            "total_cost_usd": total_cost,
            "total_tool_calls": total_tools,
            "total_tool_errors": total_tool_errors,
            "total_llm_calls": sum(r["llm_calls"] for r in results),
            "tool_success_rate_pct": round((1.0 - total_tool_errors / total_tools) * 100.0, 2) if total_tools else 100.0,
            "tools_breakdown": dict(sorted(tools_breakdown.items())),
            "results": results,
            "regressed": False,
            "regression_failed": False,
            "baseline_comparison": None,
        }

        baseline_obj: Optional[Dict[str, Any]] = None
        if isinstance(baseline, dict):
            baseline_obj = baseline
        elif baseline not in (None, ""):
            bpath = Path(baseline)
            if bpath.is_file():
                baseline_obj = load_baseline(bpath)
        elif self.baseline_path is not None and self.baseline_path.is_file():
            baseline_obj = load_baseline(self.baseline_path)

        if baseline_obj is not None:
            comparison = compare_to_baseline(
                report,
                baseline_obj,
                accuracy_tolerance_pct=self.accuracy_tolerance_pct,
                latency_tolerance_pct=self.latency_tolerance_pct,
                cost_tolerance_pct=self.cost_tolerance_pct,
            )
            report["baseline_comparison"] = comparison
            report["regressed"] = bool(comparison.get("regressed"))
            if report["regressed"] and self.fail_on_regression:
                report["regression_failed"] = True
                report["ok"] = False

        if save and self.results_dir is not None:
            self.save_report(report, self.results_dir)
        return report

    # ------------------------------------------------------------------
    # History persistence
    # ------------------------------------------------------------------
    def save_report(self, report: Dict[str, Any], output_dir: Union[str, Path]) -> Dict[str, str]:
        out = Path(output_dir)
        runs_dir = out / "runs"
        runs_dir.mkdir(parents=True, exist_ok=True)
        run_id = str(report.get("run_id") or self._new_run_id())
        run_json = runs_dir / f"{run_id}.json"
        run_html = runs_dir / f"{run_id}.html"
        json_text = json.dumps(report, ensure_ascii=False, indent=2)
        html_text = render_html_report(report)
        for target, content in ((run_json, json_text), (out / "latest.json", json_text)):
            tmp = target.with_name(target.name + ".tmp")
            tmp.write_text(content, encoding="utf-8")
            tmp.replace(target)
        for target, content in ((run_html, html_text), (out / "latest.html", html_text)):
            tmp = target.with_name(target.name + ".tmp")
            tmp.write_text(content, encoding="utf-8")
            tmp.replace(target)
        summary = {
            "run_id": run_id,
            "suite": report.get("suite", ""),
            "timestamp": report.get("timestamp", ""),
            "ok": bool(report.get("ok")),
            "passed": report.get("passed", 0),
            "total": report.get("total", 0),
            "accuracy_pct": report.get("accuracy_pct", 0.0),
            "avg_latency_ms": report.get("avg_latency_ms", 0.0),
            "total_cost_usd": report.get("total_cost_usd", 0.0),
            "total_tool_calls": report.get("total_tool_calls", 0),
            "regressed": bool(report.get("regressed")),
        }
        history_file = out / "history.jsonl"
        with history_file.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(summary, ensure_ascii=False) + "\n")
        return {"json": str(run_json), "html": str(run_html), "latest_json": str(out / "latest.json"), "latest_html": str(out / "latest.html")}


def load_history(output_dir: Union[str, Path]) -> List[Dict[str, Any]]:
    path = Path(output_dir) / "history.jsonl"
    entries: List[Dict[str, Any]] = []
    if not path.is_file():
        return entries
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            parsed = json.loads(line)
            if isinstance(parsed, dict):
                entries.append(parsed)
        except ValueError:
            continue
    return entries


def render_html_report(report: Dict[str, Any]) -> str:
    """Renders a standalone RTL Arabic/English HTML report (no external assets)."""
    esc = _html.escape
    ok = bool(report.get("ok"))
    regressed = bool(report.get("regressed"))
    passed = int(report.get("passed", 0) or 0)
    total = int(report.get("total", 0) or 0)
    accuracy = float(report.get("accuracy_pct", 0.0) or 0.0)
    avg_lat = float(report.get("avg_latency_ms", 0.0) or 0.0)
    cost = float(report.get("total_cost_usd", 0.0) or 0.0)
    tools = int(report.get("total_tool_calls", 0) or 0)
    tool_errors = int(report.get("total_tool_errors", 0) or 0)
    suite = str(report.get("suite", "default"))
    run_id = str(report.get("run_id", ""))
    timestamp = str(report.get("timestamp", ""))
    status_label = "ناجح" if ok else ("فشل الانحدار" if regressed else "فاشل")
    status_color = "#16a34a" if ok else "#dc2626"

    rows: List[str] = []
    for r in report.get("results", []):
        r_ok = bool(r.get("passed"))
        badge_color = "#16a34a" if r_ok else "#dc2626"
        tools_used = ", ".join(f"{k}×{v}" for k, v in (r.get("tools_used") or {}).items()) or "—"
        extra = []
        if r.get("error"):
            extra.append(f"error: {r['error']}")
        if r.get("details"):
            extra.append(f"details: {r['details']}")
        if r.get("threshold_failures"):
            extra.append("thresholds: " + "; ".join(r["threshold_failures"]))
        extra_html = "<br/>".join(esc(e) for e in extra) if extra else "—"
        rows.append(
            "<tr>"
            f"<td><strong>{esc(str(r.get('name', '')))}</strong><div class='muted'>{esc(str(r.get('category', '')))}</div></td>"
            f"<td><span class='badge' style='background:{badge_color}'>{'PASS' if r_ok else 'FAIL'}</span></td>"
            f"<td>{float(r.get('score', 0.0)):.2f}</td>"
            f"<td>{float(r.get('latency_ms', 0.0)):.1f} ms</td>"
            f"<td>${float(r.get('cost_usd', 0.0)):.6f}</td>"
            f"<td>{int(r.get('tool_calls', 0) or 0)} ({esc(tools_used)})</td>"
            f"<td class='details'>{extra_html}</td>"
            "</tr>"
        )
    if not rows:
        rows.append("<tr><td colspan='7'>لا توجد مهام</td></tr>")

    baseline_html = ""
    comparison = report.get("baseline_comparison")
    if isinstance(comparison, dict):
        regs = comparison.get("regressions") or []
        perfs = comparison.get("performance_regressions") or []
        reg_items = "".join(f"<li>{esc(str(x.get('message', '')))}</li>" for x in regs + perfs)
        baseline_html = (
            "<section class='card'>"
            "<h2>مقارنة بـ Baseline</h2>"
            f"<p>الدقة: {float(comparison.get('baseline_accuracy_pct', 0.0)):.2f}% ← "
            f"{float(comparison.get('current_accuracy_pct', 0.0)):.2f}% "
            f"(الفرق {float(comparison.get('accuracy_delta_pct', 0.0)):+.2f}%)</p>"
            f"<p>متوسط الزمن: {float(comparison.get('baseline_avg_latency_ms', 0.0)):.1f}ms ← "
            f"{float(comparison.get('current_avg_latency_ms', 0.0)):.1f}ms</p>"
            f"<p class='{'bad' if comparison.get('regressed') else 'good'}'>"
            f"{'تم كشف انحدار ورفض التسليم.' if comparison.get('regressed') else 'لا يوجد انحدار مقارنة بالخط الأساسي.'}</p>"
            + (f"<ul>{reg_items}</ul>" if reg_items else "")
            + "</section>"
        )

    return f"""<!doctype html>
<html lang="ar" dir="rtl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>تقرير تقييم Ethos — {esc(suite)}</title>
<style>
  :root {{ color-scheme: light dark; --bg:#f8fafc; --fg:#0f172a; --card:#ffffff; --border:#e2e8f0; --muted:#64748b; }}
  @media (prefers-color-scheme: dark) {{ :root {{ --bg:#0f172a; --fg:#e2e8f0; --card:#1e293b; --border:#334155; --muted:#94a3b8; }} }}
  * {{ box-sizing: border-box; }}
  body {{ margin:0; padding:24px; background:var(--bg); color:var(--fg); font-family: system-ui, -apple-system, 'Segoe UI', Tahoma, sans-serif; }}
  h1 {{ margin:0 0 6px; font-size:22px; }}
  h2 {{ margin:0 0 10px; font-size:17px; }}
  .muted {{ color:var(--muted); font-size:12px; }}
  .grid {{ display:grid; grid-template-columns:repeat(auto-fit, minmax(150px,1fr)); gap:12px; margin:16px 0; }}
  .card {{ background:var(--card); border:1px solid var(--border); border-radius:12px; padding:16px; margin-bottom:14px; }}
  .metric .value {{ font-size:22px; font-weight:700; margin-top:4px; }}
  .badge {{ color:#fff; border-radius:999px; padding:2px 10px; font-size:12px; font-weight:700; display:inline-block; }}
  .bad {{ color:#dc2626; font-weight:600; }}
  .good {{ color:#16a34a; font-weight:600; }}
  table {{ width:100%; border-collapse:collapse; font-size:13px; }}
  th, td {{ padding:9px 8px; border-bottom:1px solid var(--border); text-align:right; vertical-align:top; }}
  th {{ color:var(--muted); font-weight:600; }}
  .details {{ max-width:380px; word-break:break-word; font-size:12px; }}
  @media (max-width: 720px) {{ body {{ padding:12px; }} table {{ font-size:12px; }} }}
</style>
</head>
<body>
  <h1>تقرير تقييم واختبارات انحدار وكيل Ethos</h1>
  <div class="muted">الحزمة: {esc(suite)} · التشغيل: {esc(run_id)} · الوقت: {esc(timestamp)}</div>
  <div class="grid">
    <div class="card metric"><div class="muted">الحالة</div><div class="value" style="color:{status_color}">{esc(status_label)}</div></div>
    <div class="card metric"><div class="muted">الدقة المرجحة</div><div class="value">{accuracy:.2f}%</div></div>
    <div class="card metric"><div class="muted">المهام الناجحة</div><div class="value">{passed}/{total}</div></div>
    <div class="card metric"><div class="muted">متوسط الزمن</div><div class="value">{avg_lat:.1f} ms</div></div>
    <div class="card metric"><div class="muted">التكلفة</div><div class="value">${cost:.6f}</div></div>
    <div class="card metric"><div class="muted">استدعاءات الأدوات</div><div class="value">{tools} <span class="muted">(أخطاء: {tool_errors})</span></div></div>
  </div>
  {baseline_html}
  <section class="card">
    <h2>تفاصيل المهام</h2>
    <div style="overflow-x:auto">
    <table>
      <thead><tr><th>المهمة</th><th>النتيجة</th><th>الدرجة</th><th>الزمن</th><th>التكلفة</th><th>الأدوات</th><th>تفاصيل</th></tr></thead>
      <tbody>
        {''.join(rows)}
      </tbody>
    </table>
    </div>
  </section>
</body>
</html>
"""


def write_report(
    report: Dict[str, Any],
    *,
    output_dir: Optional[Union[str, Path]] = None,
    json_path: Optional[Union[str, Path]] = None,
    html_path: Optional[Union[str, Path]] = None,
) -> Dict[str, str]:
    out = Path(output_dir) if output_dir else Path(os.getenv("ETHOS_EVAL_DIR", ".eval_results"))
    out.mkdir(parents=True, exist_ok=True)
    json_target = Path(json_path) if json_path else out / "latest.json"
    html_target = Path(html_path) if html_path else out / "latest.html"
    json_target.parent.mkdir(parents=True, exist_ok=True)
    html_target.parent.mkdir(parents=True, exist_ok=True)
    json_target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    html_target.write_text(render_html_report(report), encoding="utf-8")
    return {"json": str(json_target), "html": str(html_target)}


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agent.eval_harness",
        description="تشغيل حزمة تقييم وكيل Ethos مع حفظ التاريخ ومقارنة baseline وإنشاء تقرير JSON/HTML.",
    )
    parser.add_argument("--suite", default="default", help="اسم حزمة المهام المدمجة (default)")
    parser.add_argument(
        "--output-dir",
        default=os.getenv("ETHOS_EVAL_DIR", ".eval_results"),
        help="مجلد حفظ التاريخ والتقارير (افتراضي: ETHOS_EVAL_DIR أو .eval_results)",
    )
    parser.add_argument("--baseline", default="", help="مسار ملف baseline بصيغة JSON للمقارنة")
    parser.add_argument("--update-baseline", action="store_true", help="حفظ نتيجة هذا التشغيل كـ baseline جديد في مسار --baseline")
    parser.add_argument("--no-baseline-check", action="store_true", help="تجاهل baseline حتى لو مُرر")
    parser.add_argument("--allow-regression", action="store_true", help="عدم إرجاع رمز فشل عند كشف انحدار (يُسجل فقط)")
    parser.add_argument("--accuracy-tolerance-pct", type=float, default=0.0, help="التسامح المسموح في نقاط الدقة المئوية")
    parser.add_argument("--latency-tolerance-pct", type=float, default=500.0, help="نسبة الزيادة المسموحة في متوسط الزمن")
    parser.add_argument("--cost-tolerance-pct", type=float, default=500.0, help="نسبة الزيادة المسموحة في التكلفة")
    parser.add_argument("--min-accuracy-pct", type=float, default=100.0, help="الحد الأدنى المقبول للدقة المرجحة")
    parser.add_argument("--report", default="", help="مسار ملف تقرير JSON صريح")
    parser.add_argument("--html", default="", help="مسار ملف تقرير HTML صريح")
    parser.add_argument("--no-save", action="store_true", help="عدم حفظ النتيجة في التاريخ")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = _build_arg_parser().parse_args(argv)
    baseline: Optional[Dict[str, Any]] = None
    baseline_path = Path(args.baseline) if args.baseline else None
    if args.update_baseline and baseline_path is None:
        print(json.dumps({"ok": False, "error": "--update-baseline يتطلب --baseline <path>"}, ensure_ascii=False))
        return 2
    if baseline_path is not None and not args.update_baseline and not args.no_baseline_check:
        if not baseline_path.is_file():
            print(json.dumps({"ok": False, "error": f"ملف baseline غير موجود: {baseline_path}"}, ensure_ascii=False))
            return 2
        try:
            baseline = load_baseline(baseline_path)
        except (OSError, ValueError) as exc:
            print(json.dumps({"ok": False, "error": f"ملف baseline غير صالح: {exc}"}, ensure_ascii=False))
            return 2

    try:
        from .eval_suites import build_suite
    except ImportError:  # pragma: no cover - direct script execution fallback
        from eval_suites import build_suite  # type: ignore

    try:
        tasks, suite_name = build_suite(args.suite)
    except ValueError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 2

    harness = AgentEvalHarness(
        results_dir=None if args.no_save else args.output_dir,
        accuracy_tolerance_pct=args.accuracy_tolerance_pct,
        latency_tolerance_pct=args.latency_tolerance_pct,
        cost_tolerance_pct=args.cost_tolerance_pct,
        min_accuracy_pct=args.min_accuracy_pct,
        fail_on_regression=not args.allow_regression,
    )
    report = harness.run_suite(
        tasks,
        suite_name=suite_name,
        baseline=baseline,
        save=not args.no_save,
    )
    if args.no_save and not args.report and not args.html:
        paths = {"json": "", "html": ""}
    else:
        paths = write_report(
            report,
            output_dir=args.output_dir,
            json_path=args.report or None,
            html_path=args.html or None,
        )
    if args.update_baseline and baseline_path is not None:
        save_baseline(report, baseline_path)
    summary = {
        "ok": bool(report.get("ok")),
        "suite": suite_name,
        "passed": report.get("passed", 0),
        "total": report.get("total", 0),
        "accuracy_pct": report.get("accuracy_pct", 0.0),
        "avg_latency_ms": report.get("avg_latency_ms", 0.0),
        "total_cost_usd": report.get("total_cost_usd", 0.0),
        "total_tool_calls": report.get("total_tool_calls", 0),
        "regressed": bool(report.get("regressed")),
        "report_json": paths["json"],
        "report_html": paths["html"],
    }
    print(json.dumps(summary, ensure_ascii=False))
    return 0 if report.get("ok") else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
