"""Parallel Web Search & Deep Research Engine (zero mandatory external deps)."""

from concurrent.futures import ThreadPoolExecutor
import html
import json
import os
import re
from typing import Any, Callable, Dict, List, Optional
import urllib.error
import urllib.parse
import urllib.request

from .browser import ChromeBrowser


def _parse_ddg_html(raw_html: str, limit: int = 8) -> List[Dict[str, str]]:
    results: List[Dict[str, str]] = []
    # Match DuckDuckGo HTML result blocks
    blocks = re.findall(
        r'<a[^>]+class="[^"]*result__a[^"]*"[^>]+href="([^"]+)"[^>]*>(.*?)</a>.*?'
        r'(?:<a[^>]+class="[^"]*result__snippet[^"]*"[^>]*>(.*?)</a>|<div[^>]+class="[^"]*result__snippet[^"]*"[^>]*>(.*?)</div>)',
        raw_html,
        flags=re.S | re.I,
    )
    for raw_href, raw_title, snip1, snip2 in blocks:
        href = html.unescape(raw_href)
        if "uddg=" in href:
            parsed = urllib.parse.parse_qs(urllib.parse.urlparse(href).query)
            if "uddg" in parsed:
                href = parsed["uddg"][0]
        if not href.startswith(("http://", "https://")):
            continue
        title = html.unescape(re.sub(r"<[^>]+>", " ", raw_title))
        title = re.sub(r"\s+", " ", title).strip()
        snippet = html.unescape(re.sub(r"<[^>]+>", " ", snip1 or snip2 or ""))
        snippet = re.sub(r"\s+", " ", snippet).strip()
        if title:
            results.append({"title": title, "url": href, "snippet": snippet})
        if len(results) >= limit:
            break
    return results


class ParallelDeepSearch:
    """Executes parallel web searches and concurrent deep page extraction."""

    def __init__(
        self,
        browser: ChromeBrowser,
        search_fn: Optional[Callable[[str, int], List[Dict[str, str]]]] = None,
        fetch_fn: Optional[Callable[[str], Dict[str, Any]]] = None,
    ) -> None:
        self.browser = browser
        self._custom_search_fn = search_fn
        self._custom_fetch_fn = fetch_fn

    def web_search(self, query: str, max_results: int = 8) -> List[Dict[str, str]]:
        q = query.strip()
        if not q:
            return []
        if self._custom_search_fn is not None:
            return self._custom_search_fn(q, max_results)[:max_results]

        # Optional Tavily API if configured
        tavily_key = os.getenv("TAVILY_API_KEY", "").strip()
        if tavily_key:
            try:
                body = json.dumps({"api_key": tavily_key, "query": q, "max_results": max_results}).encode("utf-8")
                req = urllib.request.Request(
                    "https://api.tavily.com/search",
                    data=body,
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=15) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                return [
                    {"title": r.get("title", ""), "url": r.get("url", ""), "snippet": r.get("content", "")[:300]}
                    for r in data.get("results", [])[:max_results]
                    if r.get("url")
                ]
            except Exception:
                pass

        # Optional SearXNG instance if configured
        searx_url = os.getenv("SEARXNG_URL", "").strip().rstrip("/")
        if searx_url:
            try:
                u = f"{searx_url}/search?q={urllib.parse.quote_plus(q)}&format=json"
                req = urllib.request.Request(u, headers={"User-Agent": "GeneralAIAgent/2.0"})
                with urllib.request.urlopen(req, timeout=15) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                return [
                    {"title": r.get("title", ""), "url": r.get("url", ""), "snippet": r.get("content", "")[:300]}
                    for r in data.get("results", [])[:max_results]
                    if r.get("url")
                ]
            except Exception:
                pass

        # Default zero-key DuckDuckGo HTML search
        url = f"https://html.duckduckgo.com/html/?q={urllib.parse.quote_plus(q)}"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) GeneralAIAgent/2.0"})
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                raw_html = resp.read(500_000).decode("utf-8", errors="replace")
            return _parse_ddg_html(raw_html, limit=max_results)
        except Exception as exc:
            return [{"error": f"Search failed: {exc}"}]

    def _fetch_page(self, url: str) -> Dict[str, Any]:
        if self._custom_fetch_fn is not None:
            return self._custom_fetch_fn(url)
        return self.browser._browse_http_fallback(url)

    @staticmethod
    def _score_relevance(text: str, terms: List[str]) -> int:
        lower = text.lower()
        return sum(lower.count(t) for t in terms if len(t) > 1)

    def deep_research(
        self,
        topic: str,
        queries: Optional[List[str]] = None,
        max_pages: int = 6,
        max_workers: int = 4,
    ) -> Dict[str, Any]:
        clean_queries = [q.strip() for q in (queries or []) if q and q.strip()]
        if not clean_queries:
            clean_queries = [topic.strip()]

        # 1. Parallel search across all sub-queries
        search_hits: List[Dict[str, str]] = []
        with ThreadPoolExecutor(max_workers=min(max_workers, max(1, len(clean_queries)))) as pool:
            for batch in pool.map(lambda q: self.web_search(q, max_results=6), clean_queries):
                for item in batch:
                    if "url" in item and item["url"]:
                        search_hits.append(item)

        # 2. Deduplicate URLs preserving order
        seen_urls = set()
        unique_candidates: List[Dict[str, str]] = []
        for hit in search_hits:
            u = hit["url"]
            if u not in seen_urls:
                seen_urls.add(u)
                unique_candidates.append(hit)
            if len(unique_candidates) >= max(1, max_pages):
                break

        # 3. Parallel deep fetch of candidate pages
        def _fetch_one(cand: Dict[str, str]) -> Dict[str, Any]:
            page = self._fetch_page(cand["url"])
            text = page.get("text", "") if "error" not in page else ""
            return {
                "title": page.get("title") or cand.get("title", ""),
                "url": cand["url"],
                "snippet": cand.get("snippet", ""),
                "content_excerpt": text[:2500],
                "error": page.get("error", ""),
            }

        findings: List[Dict[str, Any]] = []
        if unique_candidates:
            with ThreadPoolExecutor(max_workers=min(max_workers, len(unique_candidates))) as pool:
                findings = list(pool.map(_fetch_one, unique_candidates))

        terms = [t.lower() for t in re.split(r"\s+", topic) if t.strip()]
        for f in findings:
            f["relevance_score"] = self._score_relevance(
                f"{f['title']} {f['snippet']} {f['content_excerpt']}", terms
            )
        findings.sort(key=lambda x: x["relevance_score"], reverse=True)

        return {
            "topic": topic,
            "queries_executed": clean_queries,
            "sources_discovered": len(seen_urls),
            "sources_fetched": sum(1 for f in findings if f["content_excerpt"]),
            "findings": findings,
        }
