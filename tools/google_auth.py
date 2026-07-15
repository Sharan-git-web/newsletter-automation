#!/usr/bin/env python3
"""One-time (and refreshing) Google OAuth flow for Gmail send + Sheets read.

Usage (one-time, interactive - opens a browser):
    python tools/google_auth.py

Other tools (get_recipients.py, send_newsletter.py) import get_credentials()
from this module rather than re-implementing the OAuth dance.

Setup prerequisite: a Google Cloud project with the Gmail API and Sheets API
enabled, an OAuth Client ID (Desktop app) downloaded as credentials.json in
the project root. See workflows/create_newsletter.md for the full checklist.
"""
import sys
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

from _common import log_event

ROOT = Path(__file__).resolve().parent.parent
CREDENTIALS_PATH = ROOT / "credentials.json"
TOKEN_PATH = ROOT / "token.json"

SCOPES = [
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/spreadsheets.readonly",
]


def get_credentials() -> Credentials:
    """Load, refresh, or newly obtain Google OAuth credentials for Gmail + Sheets."""
    creds = None
    if TOKEN_PATH.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN_PATH), SCOPES)

    if creds and creds.valid:
        return creds

    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
        TOKEN_PATH.write_text(creds.to_json())
        log_event("google_auth", "refreshed")
        return creds

    if not CREDENTIALS_PATH.exists():
        raise RuntimeError(
            "credentials.json not found in project root. Create a Google Cloud OAuth "
            "Client ID (Desktop app) with Gmail API + Sheets API enabled and download it "
            "as credentials.json - see workflows/create_newsletter.md."
        )

    flow = InstalledAppFlow.from_client_secrets_file(str(CREDENTIALS_PATH), SCOPES)
    creds = flow.run_local_server(port=0)
    TOKEN_PATH.write_text(creds.to_json())
    log_event("google_auth", "authorized")
    return creds


def main():
    try:
        get_credentials()
    except RuntimeError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
    print(f"Google OAuth credentials ready at {TOKEN_PATH}")


if __name__ == "__main__":
    main()
