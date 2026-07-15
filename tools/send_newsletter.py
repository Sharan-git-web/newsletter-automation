#!/usr/bin/env python3
"""Send a rendered newsletter via the Gmail API with inline (cid) images.

Usage:
    python tools/send_newsletter.py --meta .tmp/output/<slug>_<date>.meta.json --test-mode
    python tools/send_newsletter.py --meta .tmp/output/<slug>_<date>.meta.json --recipients-file recipients.json

This tool never decides *whether* to send - the calling workflow must only
invoke it after the human approval gate. --test-mode sends a single copy to
SENDER_EMAIL so inline images can be verified in real Gmail before a batch
send to the full subscriber list.
"""
import argparse
import base64
import json
import os
import re
import sys
import time
from datetime import date, datetime, timezone
from email.mime.image import MIMEImage
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path

from dotenv import load_dotenv
from googleapiclient.discovery import build

from _common import log_event
from google_auth import get_credentials

ROOT = Path(__file__).resolve().parent.parent
LOGS_DIR = ROOT / ".tmp" / "logs"
CID_RE = re.compile(r'cid:([A-Za-z0-9_-]+)')
SEND_DELAY_SECONDS = 0.2


def load_meta(meta_path: Path) -> dict:
    meta = json.loads(meta_path.read_text())
    html_path = Path(meta["html_path"])
    if not html_path.exists() or not html_path.read_text().strip():
        raise RuntimeError(f"Refusing to send: rendered HTML missing or empty at {html_path}")
    meta["_html"] = html_path.read_text()
    return meta


def validate_cids(html: str, assets: list[dict]) -> None:
    referenced = set(CID_RE.findall(html))
    available = {a["cid"] for a in assets}
    missing = referenced - available
    if missing:
        raise RuntimeError(f"Refusing to send: HTML references cid(s) with no matching asset: {sorted(missing)}")


def build_message(sender: str, to_addr: str, subject: str, html: str, assets: list[dict]) -> dict:
    msg = MIMEMultipart("related")
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = to_addr
    msg.attach(MIMEText(html, "html"))

    for asset in assets:
        img_path = Path(asset["path"])
        img = MIMEImage(img_path.read_bytes())
        img.add_header("Content-ID", f"<{asset['cid']}>")
        img.add_header("Content-Disposition", "inline", filename=img_path.name)
        msg.attach(img)

    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
    return {"raw": raw}


def send_newsletter(meta_path: Path, recipients: list[dict], test_mode: bool = False) -> dict:
    load_dotenv(ROOT / ".env")
    sender = os.environ.get("SENDER_EMAIL")
    if not sender:
        raise RuntimeError("SENDER_EMAIL is not set in .env")

    meta = load_meta(meta_path)
    html = meta.pop("_html")
    validate_cids(html, meta.get("assets", []))

    if test_mode:
        recipients = [{"email": sender}]

    slug = meta["slug"]
    log_event("send", "started", slug=slug, recipient_count=len(recipients), test_mode=test_mode)

    creds = get_credentials()
    service = build("gmail", "v1", credentials=creds)

    results = {"sent": [], "failed": []}
    for recipient in recipients:
        to_addr = recipient["email"]
        try:
            body = build_message(sender, to_addr, meta["subject"], html, meta.get("assets", []))
            service.users().messages().send(userId="me", body=body).execute()
            results["sent"].append(to_addr)
            log_event("send", "delivered", slug=slug, to=to_addr)
        except Exception as exc:  # noqa: BLE001 - one bad address must not abort the batch
            results["failed"].append({"email": to_addr, "error": str(exc)})
            log_event("send", "failed", slug=slug, to=to_addr, error=str(exc))
        time.sleep(SEND_DELAY_SECONDS)

    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    summary_path = LOGS_DIR / f"{slug}_{date.today().strftime('%Y%m%d')}_send_summary.json"
    summary = {
        "slug": slug,
        "sent_at": datetime.now(timezone.utc).isoformat(),
        "test_mode": test_mode,
        "sent_count": len(results["sent"]),
        "failed_count": len(results["failed"]),
        "failed": results["failed"],
    }
    summary_path.write_text(json.dumps(summary, indent=2))

    meta_path_data = json.loads(meta_path.read_text())
    meta_path_data.update(
        {
            "status": "sent" if not test_mode else "test_sent",
            "approval_status": "approved",
            "recipient_count": len(results["sent"]),
            "sent_at": summary["sent_at"],
        }
    )
    meta_path.write_text(json.dumps(meta_path_data, indent=2))

    log_event("send", "completed", slug=slug, sent=len(results["sent"]), failed=len(results["failed"]))
    return {"summary_path": str(summary_path), **summary}


def main():
    parser = argparse.ArgumentParser(description="Send a rendered newsletter via Gmail with inline images.")
    parser.add_argument("--meta", required=True, help="Path to the .meta.json produced by render_newsletter.py")
    parser.add_argument("--recipients-file", help="Path to a JSON file with a list of {\"email\": ...} objects")
    parser.add_argument("--test-mode", action="store_true", help="Send only to SENDER_EMAIL, ignoring --recipients-file")
    args = parser.parse_args()

    meta_path = Path(args.meta)

    recipients = []
    if not args.test_mode:
        if not args.recipients_file:
            print("ERROR: --recipients-file is required unless --test-mode is set", file=sys.stderr)
            sys.exit(1)
        recipients = json.loads(Path(args.recipients_file).read_text())
        if not recipients:
            print("ERROR: recipients file is empty, nothing to send", file=sys.stderr)
            sys.exit(1)

    try:
        result = send_newsletter(meta_path, recipients, test_mode=args.test_mode)
    except RuntimeError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)

    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
