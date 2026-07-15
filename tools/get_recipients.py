#!/usr/bin/env python3
"""Read, validate, and dedupe the subscriber list from a Google Sheet.

Usage:
    python tools/get_recipients.py [--sheet-id ID] [--range 'Sheet1!A:Z']

Expects a header row containing an "Email" column (case-insensitive).
Any other columns (Name, Company, ...) are carried through per-recipient
for future personalization. Prints a JSON list of {email, ...} to stdout.
"""
import argparse
import json
import os
import re
import sys
from pathlib import Path

from dotenv import load_dotenv
from googleapiclient.discovery import build

from _common import log_event
from google_auth import get_credentials

ROOT = Path(__file__).resolve().parent.parent
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
DEFAULT_RANGE = "A:Z"


def get_recipients(sheet_id: str, sheet_range: str = DEFAULT_RANGE) -> list[dict]:
    log_event("recipients", "started", sheet_id=sheet_id)

    try:
        creds = get_credentials()
        service = build("sheets", "v4", credentials=creds)
        result = service.spreadsheets().values().get(spreadsheetId=sheet_id, range=sheet_range).execute()
    except Exception as exc:
        log_event("recipients", "error", sheet_id=sheet_id, error=str(exc))
        raise

    rows = result.get("values", [])
    if not rows:
        log_event("recipients", "completed", sheet_id=sheet_id, count=0)
        return []

    header = [h.strip().lower() for h in rows[0]]
    if "email" not in header:
        error = "Sheet header row must include an 'Email' column"
        log_event("recipients", "error", sheet_id=sheet_id, error=error)
        raise RuntimeError(error)
    email_idx = header.index("email")

    seen = set()
    recipients = []
    for row in rows[1:]:
        if email_idx >= len(row):
            continue
        email = row[email_idx].strip()
        if not email or not EMAIL_RE.match(email):
            continue
        key = email.lower()
        if key in seen:
            continue
        seen.add(key)

        record = {"email": email}
        for i, col in enumerate(header):
            if i == email_idx or i >= len(row):
                continue
            value = row[i].strip()
            if value:
                record[col] = value
        recipients.append(record)

    log_event("recipients", "completed", sheet_id=sheet_id, count=len(recipients))
    return recipients


def main():
    load_dotenv(ROOT / ".env")
    parser = argparse.ArgumentParser(description="Read subscriber emails from the configured Google Sheet.")
    parser.add_argument("--sheet-id", default=os.environ.get("GOOGLE_SHEET_ID"), help="Google Sheet ID (defaults to GOOGLE_SHEET_ID in .env)")
    parser.add_argument("--range", dest="sheet_range", default=DEFAULT_RANGE, help="A1 notation range to read")
    args = parser.parse_args()

    if not args.sheet_id:
        print("ERROR: no --sheet-id given and GOOGLE_SHEET_ID is not set in .env", file=sys.stderr)
        sys.exit(1)

    try:
        recipients = get_recipients(args.sheet_id, args.sheet_range)
    except RuntimeError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)

    print(json.dumps(recipients, indent=2))


if __name__ == "__main__":
    main()
