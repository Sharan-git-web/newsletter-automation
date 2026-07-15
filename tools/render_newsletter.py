#!/usr/bin/env python3
"""Render a content JSON into a single email-safe HTML newsletter.

Usage:
    python tools/render_newsletter.py --content path/to/content.json

Reads a content JSON (see CONTENT_SCHEMA note below), fills
templates/newsletter_base.html.jinja, and writes:
  .tmp/output/<slug>_<YYYYMMDD>.html       (the email body)
  .tmp/output/<slug>_<YYYYMMDD>.meta.json  (metadata + asset/cid map for sending)

Content JSON shape:
{
  "topic": str, "subject": str, "preview_text": str,
  "date": str (optional, defaults to today),
  "intro": str (optional),
  "sections": [
    {"heading": str, "paragraphs": [str] (optional), "bullets": [str] (optional),
     "image_path": str (optional, local PNG path), "alt": str, "caption": str}
  ],
  "cta": {"text": str, "url": str} (optional),
  "sources": [{"title": str, "url": str}] (optional),
  "sender_name": str, "unsubscribe_url": str
}
"""
import argparse
import json
import sys
from datetime import date
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from _common import log_event, slugify

ROOT = Path(__file__).resolve().parent.parent
TEMPLATES_DIR = ROOT / "templates"
OUTPUT_DIR = ROOT / ".tmp" / "output"
MAX_RECOMMENDED_BYTES = 100 * 1024


def build_context(content: dict) -> tuple[dict, list[dict]]:
    """Returns (jinja context, assets list of {cid, path}) from raw content JSON."""
    assets = []
    sections = []
    for idx, section in enumerate(content.get("sections", []), start=1):
        infographic = None
        image_path = section.get("image_path")
        if image_path:
            path = Path(image_path)
            if not path.is_absolute():
                path = ROOT / path
            if not path.exists():
                raise FileNotFoundError(f"image_path does not exist: {path}")
            cid = f"infographic{idx}"
            infographic = {"cid": cid, "alt": section.get("alt", ""), "caption": section.get("caption", "")}
            assets.append({"cid": cid, "path": str(path)})
        sections.append(
            {
                "heading": section["heading"],
                "paragraphs": section.get("paragraphs", []),
                "bullets": section.get("bullets", []),
                "infographic": infographic,
            }
        )

    context = {
        "subject": content["subject"],
        "preview_text": content.get("preview_text", ""),
        "topic": content["topic"],
        "date": content.get("date") or date.today().strftime("%B %-d, %Y"),
        "intro": content.get("intro", ""),
        "sections": sections,
        "cta": content.get("cta"),
        "sources": content.get("sources", []),
        "sender_name": content.get("sender_name", "Newsletter"),
        "unsubscribe_url": content.get("unsubscribe_url", "#"),
    }
    return context, assets


def render_newsletter(content: dict) -> dict:
    slug = content.get("slug") or slugify(content["topic"])
    log_event("render", "started", slug=slug)

    try:
        context, assets = build_context(content)

        env = Environment(
            loader=FileSystemLoader(str(TEMPLATES_DIR)),
            autoescape=select_autoescape(["html", "jinja"]),
        )
        template = env.get_template("newsletter_base.html.jinja")
        html = template.render(**context)
    except (KeyError, FileNotFoundError) as exc:
        log_event("render", "error", slug=slug, error=str(exc))
        raise

    size_bytes = len(html.encode("utf-8"))
    if size_bytes > MAX_RECOMMENDED_BYTES:
        log_event("render", "warning", slug=slug, message=f"HTML is {size_bytes} bytes, exceeds {MAX_RECOMMENDED_BYTES}")

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    date_stamp = date.today().strftime("%Y%m%d")
    html_path = OUTPUT_DIR / f"{slug}_{date_stamp}.html"
    html_path.write_text(html)

    meta = {
        "topic": content["topic"],
        "slug": slug,
        "subject": context["subject"],
        "generated_at": date.today().isoformat(),
        "status": "draft",
        "version": 1,
        "assets": assets,
        "html_path": str(html_path),
        "recipient_count": None,
        "approval_status": "pending",
        "size_bytes": size_bytes,
    }
    meta_path = OUTPUT_DIR / f"{slug}_{date_stamp}.meta.json"

    # bump version if a draft for this slug/date already exists
    if meta_path.exists():
        try:
            existing = json.loads(meta_path.read_text())
            meta["version"] = existing.get("version", 1) + 1
        except (json.JSONDecodeError, OSError):
            pass

    meta_path.write_text(json.dumps(meta, indent=2))
    log_event("render", "completed", slug=slug, html_path=str(html_path), size_bytes=size_bytes)

    return {"html_path": str(html_path), "meta_path": str(meta_path), "meta": meta}


def main():
    parser = argparse.ArgumentParser(description="Render a newsletter content JSON into email-safe HTML.")
    parser.add_argument("--content", required=True, help="Path to content JSON")
    args = parser.parse_args()

    content = json.loads(Path(args.content).read_text())

    try:
        result = render_newsletter(content)
    except (KeyError, FileNotFoundError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)

    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
