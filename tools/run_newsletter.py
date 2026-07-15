#!/usr/bin/env python3
"""Run the full newsletter pipeline standalone: research, draft, render,
preview, and (with your explicit confirmation) send. One command, no chat
session required.

Usage:
    python tools/run_newsletter.py "<topic>"
    python tools/run_newsletter.py "<topic>" --force-refresh --no-open

This chains every step end to end, including sending - but it will always
stop and ask you to type a confirmation before a test send and again before
the real batch send. That confirmation is not optional and there is no flag
to skip it: sending to real subscribers always requires a human to say so.
"""
import argparse
import json
import os
import sys
import webbrowser
from pathlib import Path

from dotenv import load_dotenv

from draft_newsletter import draft_newsletter
from get_recipients import get_recipients
from render_newsletter import render_newsletter
from research_topic import research_topic
from send_newsletter import send_newsletter

ROOT = Path(__file__).resolve().parent.parent


def confirm(prompt: str, default_yes: bool) -> bool:
    suffix = "[Y/n]" if default_yes else "[y/N]"
    answer = input(f"{prompt} {suffix}: ").strip().lower()
    if not answer:
        return default_yes
    return answer in ("y", "yes")


def run(topic: str, force_refresh: bool, open_browser: bool) -> None:
    load_dotenv(ROOT / ".env")

    print(f"[1/6] Researching '{topic}'...")
    try:
        research = research_topic(topic, force_refresh=force_refresh)
    except RuntimeError as exc:
        print(f"ERROR during research: {exc}", file=sys.stderr)
        sys.exit(1)
    print(f"      {len(research.get('results', []))} sources found (cache_hit={research.get('_cache_hit', False)})")

    print("[2/6] Drafting...")
    try:
        content = draft_newsletter(research)
    except RuntimeError as exc:
        print(f"ERROR during drafting: {exc}", file=sys.stderr)
        sys.exit(1)
    print(f"      Subject: {content['subject']}")

    print("[3/6] Rendering...")
    result = render_newsletter(content)
    html_path = Path(result["html_path"])
    meta_path = Path(result["meta_path"])
    print(f"      {html_path}")

    if open_browser:
        webbrowser.open(f"file://{html_path}")

    print("\n[4/6] Review the draft that just opened in your browser.")
    input("      Press Enter once you've read it (Ctrl+C to quit without sending anything)... ")

    print("\n[5/6] Loading recipients...")
    sheet_id = os.environ.get("GOOGLE_SHEET_ID")
    if not sheet_id:
        print(f"ERROR: GOOGLE_SHEET_ID is not set in .env. Draft is saved at {html_path}.", file=sys.stderr)
        sys.exit(1)
    try:
        recipients = get_recipients(sheet_id)
    except RuntimeError as exc:
        print(f"ERROR loading recipients: {exc}", file=sys.stderr)
        print(f"Draft is saved at {html_path} - fix the issue and send manually later.")
        sys.exit(1)
    print(f"      {len(recipients)} valid recipient(s) found in the sheet.")

    sender_email = os.environ.get("SENDER_EMAIL", "(unknown)")
    if not confirm(f"\nSend a TEST copy to yourself ({sender_email}) now?", default_yes=True):
        print(f"Stopped. Draft is saved at {html_path} - resume manually whenever you're ready.")
        return

    print("[6/6] Sending test...")
    send_newsletter(meta_path, [], test_mode=True)
    print(f"      Test sent to {sender_email}. Go check your inbox before continuing.")

    if not confirm(f"\nDid the test look right? Send to all {len(recipients)} subscriber(s) now?", default_yes=False):
        recipients_path = ROOT / ".tmp" / "output" / f"{content['slug']}_recipients.json"
        recipients_path.write_text(json.dumps(recipients, indent=2))
        print(
            f"Stopped before the real send. Draft is saved at {html_path} - resume manually whenever you're ready:\n"
            f"  python tools/send_newsletter.py --meta {meta_path} --recipients-file {recipients_path}"
        )
        return

    print(f"Sending to all {len(recipients)} subscriber(s)...")
    summary = send_newsletter(meta_path, recipients, test_mode=False)
    print(f"Done. Sent: {summary['sent_count']}, Failed: {summary['failed_count']}")


def main():
    parser = argparse.ArgumentParser(description="Run the full newsletter pipeline, including sending.")
    parser.add_argument("topic", help="Newsletter topic")
    parser.add_argument("--force-refresh", action="store_true", help="Bypass the research cache")
    parser.add_argument("--no-open", action="store_true", help="Don't auto-open the draft in a browser")
    args = parser.parse_args()

    try:
        run(args.topic, args.force_refresh, open_browser=not args.no_open)
    except KeyboardInterrupt:
        print("\nStopped. Nothing further was sent.")
        sys.exit(1)


if __name__ == "__main__":
    main()
