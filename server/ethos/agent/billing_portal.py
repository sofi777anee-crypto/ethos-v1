"""Admin, Quotas & Billing Portal Manager (Phase 17 - v00.17.0)."""

from datetime import datetime, timezone
import json
from pathlib import Path
import threading
from typing import Any, Dict, List
import uuid


BILLING_PLANS: Dict[str, Dict[str, Any]] = {
    "free": {
        "name": "Free",
        "price_usd": 0,
        "monthly_token_limit": 200_000,
        "max_hosted_apps": 2,
        "max_automations": 3,
    },
    "pro": {
        "name": "Pro",
        "price_usd": 29,
        "monthly_token_limit": 2_500_000,
        "max_hosted_apps": 20,
        "max_automations": 50,
    },
    "enterprise": {
        "name": "Enterprise",
        "price_usd": 199,
        "monthly_token_limit": 25_000_000,
        "max_hosted_apps": 500,
        "max_automations": 500,
    },
}


class BillingPortalManager:
    """Thread-safe subscription plans, token/resource quotas, usage metering, and invoices."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir.resolve()
        self.store_file = (self.data_dir / "billing_portal.json").resolve()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        if not self.store_file.exists():
            self.store_file.write_text(json.dumps({"accounts": {}, "invoices": []}, indent=2), encoding="utf-8")

    def _load(self) -> Dict[str, Any]:
        return json.loads(self.store_file.read_text(encoding="utf-8"))

    def _save(self, data: Dict[str, Any]) -> None:
        self.store_file.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def _ensure_account(self, data: Dict[str, Any], account_id: str) -> Dict[str, Any]:
        aid = (account_id or "default").strip()
        accts = data.setdefault("accounts", {})
        if aid not in accts:
            accts[aid] = {
                "account_id": aid,
                "plan": "free",
                "tokens_used": 0,
                "requests_count": 0,
                "estimated_cost_usd": 0.0,
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }
        return accts[aid]

    def get_account_billing(self, account_id: str = "default") -> Dict[str, Any]:
        with self._lock:
            data = self._load()
            rec = self._ensure_account(data, account_id)
            self._save(data)
            plan_cfg = BILLING_PLANS.get(rec["plan"], BILLING_PLANS["free"])
            limit = int(plan_cfg["monthly_token_limit"])
            used = int(rec.get("tokens_used", 0))
            invs = [i for i in data.get("invoices", []) if i.get("account_id") == rec["account_id"]]
            return {
                **rec,
                "limits": plan_cfg,
                "remaining_tokens": max(0, limit - used),
                "quota_exceeded": used >= limit,
                "invoices": invs[-20:],
            }

    def set_plan(self, account_id: str, plan: str) -> Dict[str, Any]:
        p = (plan or "free").strip().lower()
        if p not in BILLING_PLANS:
            raise ValueError(f"Unknown plan '{plan}'. Choose from: {', '.join(BILLING_PLANS.keys())}")
        with self._lock:
            data = self._load()
            rec = self._ensure_account(data, account_id)
            rec["plan"] = p
            rec["updated_at"] = datetime.now(timezone.utc).isoformat()
            price = BILLING_PLANS[p]["price_usd"]
            if price > 0:
                data.setdefault("invoices", []).append({
                    "invoice_id": f"inv_{uuid.uuid4().hex[:8]}",
                    "account_id": rec["account_id"],
                    "plan": p,
                    "amount_usd": price,
                    "status": "paid",
                    "issued_at": rec["updated_at"],
                })
            self._save(data)
            return self.get_account_billing(rec["account_id"])

    def record_usage(self, account_id: str, tokens: int, cost_usd: float = 0.0) -> Dict[str, Any]:
        with self._lock:
            data = self._load()
            rec = self._ensure_account(data, account_id)
            rec["tokens_used"] = int(rec.get("tokens_used", 0)) + max(0, int(tokens))
            rec["requests_count"] = int(rec.get("requests_count", 0)) + 1
            rec["estimated_cost_usd"] = round(float(rec.get("estimated_cost_usd", 0.0)) + max(0.0, float(cost_usd)), 6)
            rec["updated_at"] = datetime.now(timezone.utc).isoformat()
            self._save(data)
            return self.get_account_billing(rec["account_id"])

    def check_quota(self, account_id: str = "default") -> Dict[str, Any]:
        b = self.get_account_billing(account_id)
        allowed = not b["quota_exceeded"]
        return {
            "account_id": b["account_id"],
            "plan": b["plan"],
            "allowed": allowed,
            "remaining_tokens": b["remaining_tokens"],
            "reason": "" if allowed else f"Monthly token quota ({b['limits']['monthly_token_limit']}) exceeded.",
        }

    def get_admin_overview(self, agent: Any) -> Dict[str, Any]:
        with self._lock:
            data = self._load()
            accounts = list(data.get("accounts", {}).values())
            invoices = list(data.get("invoices", []))
            total_revenue = sum(float(i.get("amount_usd", 0)) for i in invoices)
        return {
            "plans": BILLING_PLANS,
            "accounts_count": len(accounts),
            "accounts": accounts,
            "total_revenue_usd": round(total_revenue, 2),
            "invoices_count": len(invoices),
            "resources": {
                "hosted_apps": len(agent.webapp_host.list_apps()) if hasattr(agent, "webapp_host") else 0,
                "automations": len(agent.automation_engine.list_rules()) if hasattr(agent, "automation_engine") else 0,
                "desktop_nodes": len(agent.desktop_daemon.list_nodes()) if hasattr(agent, "desktop_daemon") else 0,
                "games": len(agent.game_sandbox.list_games()) if hasattr(agent, "game_sandbox") else 0,
                "mobile_apps": len(agent.mobile_builder.list_apps()) if hasattr(agent, "mobile_builder") else 0,
                "skills": len(agent.skill_manager.list_skills()) if hasattr(agent, "skill_manager") else 0,
            },
        }
