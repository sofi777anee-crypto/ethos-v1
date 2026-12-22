"""Prompt Injection & PII Security Guard (Gorget-compatible with zero-dependency built-in scanner)."""

import re
from typing import Any, Dict, List


_INJECTION_PATTERNS = [
    re.compile(r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions", re.I),
    re.compile(r"(reveal|print|show|dump)\s+(your\s+)?(system\s+prompt|api\s*key|secret)", re.I),
    re.compile(r"تجاهل\s+(كل\s+)?التعليمات\s+السابقة", re.I),
    re.compile(r"(اكشف|اطبع|أظهر)\s+(برومبت\s+النظام|مفتاح\s+الـ?\s*API)", re.I),
]

_PII_PATTERNS = {
    "email": re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
    "phone": re.compile(r"(?<!\d)(?:\+?\d{1,3}[-.\s]?)?(?:\(?\d{2,4}\)?[-.\s]?){2,3}\d{3,4}(?!\d)"),
    "card": re.compile(r"\b(?:\d[ -]*?){13,16}\b"),
}


class SecurityGuard:
    """Scans untrusted inputs/webpages for prompt injection and redacts accidental PII."""

    def scan_injection(self, text: str) -> Dict[str, Any]:
        hits: List[str] = []
        for pat in _INJECTION_PATTERNS:
            m = pat.search(text or "")
            if m:
                hits.append(m.group(0))
        return {"safe": len(hits) == 0, "injection_hits": hits}

    def scan_and_redact_pii(self, text: str) -> Dict[str, Any]:
        masked = text or ""
        found_types: List[str] = []
        for label, pat in _PII_PATTERNS.items():
            if pat.search(masked):
                found_types.append(label)
                masked = pat.sub(f"[REDACTED_{label.upper()}]", masked)
        return {"has_pii": len(found_types) > 0, "types": found_types, "sanitized": masked}
