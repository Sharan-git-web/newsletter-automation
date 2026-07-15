#!/usr/bin/env python3
"""Generate a single infographic PNG via Gemini's image model ("Nano Banana").

Usage:
    python tools/generate_infographic.py "<prompt>" --slug my-topic --name stat-1

Saves to .tmp/assets/<slug>/<name>.png and prints the file path on success.
Exits non-zero on failure so callers can skip this visual without blocking
the rest of the newsletter.
"""
import argparse
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

from _common import log_event

ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = ROOT / ".tmp" / "assets"
MODEL = "gemini-2.5-flash-image"

STYLE_SUFFIX = (
    " Clean modern infographic style, flat design, high contrast, minimal and "
    "short text only (a title and at most one short label/number) since exact "
    "text rendering is unreliable — favor icons, shapes, and color to convey "
    "the point. 1024x1024, no watermark."
)


def generate_infographic(prompt: str, slug: str, name: str) -> Path:
    load_dotenv(ROOT / ".env")
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not set in .env")

    log_event("infographic", "started", slug=slug, name=name, prompt=prompt)

    from google import genai

    try:
        client = genai.Client(api_key=api_key)
        response = client.models.generate_content(
            model=MODEL,
            contents=[prompt + STYLE_SUFFIX],
        )

        image_bytes = None
        for part in response.candidates[0].content.parts:
            inline_data = getattr(part, "inline_data", None)
            if inline_data is not None:
                image_bytes = inline_data.data
                break

        if image_bytes is None:
            raise RuntimeError("Gemini response contained no image data")
    except Exception as exc:
        log_event("infographic", "error", slug=slug, name=name, error=str(exc))
        raise

    out_dir = ASSETS_DIR / slug
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{name}.png"
    out_path.write_bytes(image_bytes)
    log_event("infographic", "completed", slug=slug, name=name, path=str(out_path))
    return out_path


def main():
    parser = argparse.ArgumentParser(description="Generate an infographic PNG via Gemini Nano Banana.")
    parser.add_argument("prompt", help="Description of the infographic to generate")
    parser.add_argument("--slug", required=True, help="Newsletter topic slug (subfolder under .tmp/assets/)")
    parser.add_argument("--name", required=True, help="Output filename without extension")
    args = parser.parse_args()

    try:
        out_path = generate_infographic(args.prompt, args.slug, args.name)
    except Exception as exc:  # noqa: BLE001 - surfaced to caller, run must not crash
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)

    print(str(out_path))


if __name__ == "__main__":
    main()
