#!/usr/bin/env python3
"""Research a topic via the Tavily Search API (free tier) and cache raw findings.

Usage:
    python tools/research_topic.py "<topic>" [--force-refresh] [--max-age-hours N] [--max-results N]

Writes/reads .tmp/research/<slug>.json and prints the resulting JSON to stdout.

Note: Tavily is a search API, not an LLM - it returns a short synthesized
`answer` plus raw source `results` (title/url/content snippet/score), not a
pre-structured executive_summary/key_insights/statistics breakdown. Turning
these raw results into newsletter-ready insights and stats is judgment work
for the agent during the drafting step, not something this tool does.
"""
import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests
from dotenv import load_dotenv

from _common import log_event, slugify

ROOT = Path(__file__).resolve().parent.parent
RESEARCH_DIR = ROOT / ".tmp" / "research"
TAVILY_URL = "https://api.tavily.com/search"
MAX_RETRIES = 3


def cache_path(slug: str) -> Path:
    return RESEARCH_DIR / f"{slug}.json"


def load_cached(slug: str, max_age_hours: float):
    path = cache_path(slug)
    if not path.exists():
        return None
    data = json.loads(path.read_text())
    generated_at = datetime.fromisoformat(data["generated_at"])
    age_hours = (datetime.now(timezone.utc) - generated_at).total_seconds() / 3600
    if age_hours > max_age_hours:
        return None
    return data


def call_tavily(topic: str, api_key: str, max_results: int) -> dict:
    payload = {
        "api_key": api_key,
        "query": topic,
        "search_depth": "advanced",
        "include_answer": "advanced",
        "include_raw_content": False,
        "max_results": max_results,
    }
    headers = {"Content-Type": "application/json"}

    last_error = None
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            resp = requests.post(TAVILY_URL, headers=headers, json=payload, timeout=60)
            if resp.status_code == 429 or resp.status_code >= 500:
                last_error = f"HTTP {resp.status_code}: {resp.text[:300]}"
                time.sleep(2 ** attempt)
                continue
            resp.raise_for_status()
            body = resp.json()
            return {
                "query": body.get("query", topic),
                "answer": body.get("answer", ""),
                "results": [
                    {
                        "title": r.get("title", ""),
                        "url": r.get("url", ""),
                        "content": r.get("content", ""),
                        "score": r.get("score"),
                    }
                    for r in body.get("results", [])
                ],
            }
        except (requests.RequestException, KeyError, json.JSONDecodeError) as exc:
            last_error = str(exc)
            time.sleep(2 ** attempt)

    raise RuntimeError(f"Tavily research failed after {MAX_RETRIES} attempts: {last_error}")


def research_topic(topic: str, force_refresh: bool = False, max_age_hours: float = 24.0, max_results: int = 8) -> dict:
    load_dotenv(ROOT / ".env")
    api_key = os.environ.get("TAVILY_API_KEY")
    if not api_key:
        raise RuntimeError("TAVILY_API_KEY is not set in .env")

    slug = slugify(topic)
    RESEARCH_DIR.mkdir(parents=True, exist_ok=True)

    if not force_refresh:
        cached = load_cached(slug, max_age_hours)
        if cached is not None:
            cached["_cache_hit"] = True
            log_event("research", "cache_hit", slug=slug, topic=topic)
            return cached

    log_event("research", "started", slug=slug, topic=topic)
    try:
        result = call_tavily(topic, api_key, max_results)
    except RuntimeError as exc:
        log_event("research", "error", slug=slug, topic=topic, error=str(exc))
        raise
    result.update(
        {
            "topic": topic,
            "slug": slug,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "source": "tavily",
            "_cache_hit": False,
        }
    )
    cache_path(slug).write_text(json.dumps(result, indent=2))
    log_event("research", "completed", slug=slug, topic=topic, result_count=len(result["results"]))
    return result


def main():
    parser = argparse.ArgumentParser(description="Research a topic via Tavily for newsletter drafting.")
    parser.add_argument("topic", help="Newsletter topic to research")
    parser.add_argument("--force-refresh", action="store_true", help="Bypass cache and re-fetch")
    parser.add_argument("--max-age-hours", type=float, default=24.0, help="Cache freshness window in hours")
    parser.add_argument("--max-results", type=int, default=8, help="Number of source results to fetch")
    args = parser.parse_args()

    try:
        result = research_topic(args.topic, args.force_refresh, args.max_age_hours, args.max_results)
    except RuntimeError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)

    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
