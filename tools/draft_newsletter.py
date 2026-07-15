#!/usr/bin/env python3
"""Turn raw research JSON into a newsletter content JSON, no LLM chat session required.

Usage:
    python tools/draft_newsletter.py --research .tmp/research/<slug>.json
    python tools/draft_newsletter.py --research .tmp/research/<slug>.json --out .tmp/output/<slug>_content.json

Calls Gemini's text model (not the image model - this has a real free tier)
to write copy for a fixed 7-section structure: Hook, Why It Matters This Week,
Explain the Concept, Visual Diagram, Real-World Examples, Industry Outlook,
Key Takeaway (3 bullets). Sources and the CTA link are built directly from the
research JSON's own results, never invented by the model, so nothing in the
output can cite a URL that wasn't actually in the source material.

This is the one step in the pipeline that needs an LLM at all - everything
else (research, render, recipients, send) is plain deterministic API calls.
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path

from dotenv import load_dotenv

from _common import log_event

ROOT = Path(__file__).resolve().parent.parent
MODEL = "gemini-2.5-flash"
MAX_RETRIES = 3

SECTION_NAMES = [
    "Hook",
    "Why It Matters This Week",
    "Explain the Concept",
    "Visual Diagram",
    "Real-World Examples",
    "Industry Outlook",
    "Key Takeaway",
]

RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "subject": {"type": "string"},
        "preview_text": {"type": "string"},
        "cta_text": {"type": "string"},
        "sections": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "heading": {"type": "string", "enum": SECTION_NAMES},
                    "paragraphs": {"type": "array", "items": {"type": "string"}},
                    "bullets": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["heading", "paragraphs", "bullets"],
            },
        },
    },
    "required": ["subject", "preview_text", "cta_text", "sections"],
}

DIAGRAM_DISCLAIMER = (
    "(A generated infographic isn't available for this issue - image generation is "
    "currently blocked by a billing requirement on the Gemini API key. Here's the "
    "core mechanism in text form instead:)"
)

PROMPT_TEMPLATE = """You are drafting a newsletter issue from research material. Do not invent \
facts, numbers, or sources beyond what's in the research below - if the research is thin on a \
point, keep that section shorter rather than making something up.

Topic: {topic}
Research answer: {answer}
Source excerpts:
{excerpts}

Write newsletter copy as JSON matching the schema. Requirements:
- Exactly 7 sections, in this order, with these exact headings: {sections}
- "Hook": 1 short punchy paragraph, no heading fluff, grabs attention immediately.
- "Why It Matters This Week": 1 paragraph on why this is relevant right now.
- "Explain the Concept": 1-2 paragraphs explaining the core idea clearly for a general tech-literate reader.
- "Visual Diagram": 1-2 paragraphs describing the core mechanism/process/flow as a step-by-step \
  text description (e.g. "Step A -> Step B -> Step C"). Do not mention images or infographics - \
  just describe the process itself.
- "Real-World Examples": 2-4 short paragraphs, each one a concrete example or use case.
- "Industry Outlook": 1 paragraph on where this is heading / its broader significance.
- "Key Takeaway": leave paragraphs empty, put exactly 3 short bullets summarizing the issue.
- subject: an email subject line, punchy, under 70 characters.
- preview_text: an email preview/preheader line, under 120 characters, complements the subject.
- cta_text: button text for a "read more" call-to-action (do not include a URL, just the label).
"""


def build_prompt(research: dict) -> str:
    excerpts = "\n\n".join(
        f"- {r['title']} ({r['url']}):\n  {r['content'][:600]}"
        for r in research.get("results", [])[:6]
    )
    return PROMPT_TEMPLATE.format(
        topic=research["topic"],
        answer=research.get("answer", ""),
        excerpts=excerpts or "(no source excerpts available)",
        sections=", ".join(SECTION_NAMES),
    )


def call_gemini(prompt: str, api_key: str) -> dict:
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key)
    config = types.GenerateContentConfig(
        response_mime_type="application/json",
        response_schema=RESPONSE_SCHEMA,
    )

    transient_markers = ("RESOURCE_EXHAUSTED", "429", "500", "502", "503", "504", "UNAVAILABLE")
    last_error = None
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            response = client.models.generate_content(model=MODEL, contents=[prompt], config=config)
            return json.loads(response.text)
        except Exception as exc:  # noqa: BLE001 - retry only on transient failures
            last_error = str(exc)
            if not any(marker in last_error for marker in transient_markers):
                raise
            time.sleep(2 ** attempt)

    raise RuntimeError(f"Gemini drafting failed after {MAX_RETRIES} attempts: {last_error}")


def draft_newsletter(research: dict, sender_name: str = "", unsubscribe_url: str = "") -> dict:
    load_dotenv(ROOT / ".env")
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not set in .env")

    slug = research["slug"]
    log_event("draft", "started", slug=slug)

    try:
        prompt = build_prompt(research)
        drafted = call_gemini(prompt, api_key)
    except (RuntimeError, KeyError) as exc:
        log_event("draft", "error", slug=slug, error=str(exc))
        raise

    sections = []
    for section in drafted["sections"]:
        entry = {"heading": section["heading"], "paragraphs": section.get("paragraphs", [])}
        if section["heading"] == "Visual Diagram" and entry["paragraphs"]:
            entry["paragraphs"] = [DIAGRAM_DISCLAIMER] + entry["paragraphs"]
        if section.get("bullets"):
            entry["bullets"] = section["bullets"]
        sections.append(entry)

    results = research.get("results", [])
    top_result = results[0] if results else None
    sender_email = os.environ.get("SENDER_EMAIL", "")

    content = {
        "topic": research["topic"],
        "slug": slug,
        "subject": drafted["subject"],
        "preview_text": drafted["preview_text"],
        "sections": sections,
        "cta": (
            {"text": drafted["cta_text"], "url": top_result["url"]}
            if top_result and drafted.get("cta_text")
            else None
        ),
        "sources": [{"title": r["title"], "url": r["url"]} for r in results[:5]],
        "sender_name": sender_name or "Newsletter",
        "unsubscribe_url": unsubscribe_url or (f"mailto:{sender_email}?subject=Unsubscribe" if sender_email else "#"),
    }

    log_event("draft", "completed", slug=slug)
    return content


def main():
    parser = argparse.ArgumentParser(description="Draft newsletter content JSON from a research JSON file.")
    parser.add_argument("--research", required=True, help="Path to a research JSON produced by research_topic.py")
    parser.add_argument("--out", help="Output path for content JSON (defaults to .tmp/output/<slug>_content.json)")
    parser.add_argument("--sender-name", default="", help="Override sender display name")
    parser.add_argument("--unsubscribe-url", default="", help="Override unsubscribe URL")
    args = parser.parse_args()

    research = json.loads(Path(args.research).read_text())

    try:
        content = draft_newsletter(research, args.sender_name, args.unsubscribe_url)
    except RuntimeError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)

    out_path = Path(args.out) if args.out else ROOT / ".tmp" / "output" / f"{content['slug']}_content.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(content, indent=2))
    print(str(out_path))


if __name__ == "__main__":
    main()
