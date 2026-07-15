"""Shared helpers for newsletter tool scripts: not a CLI entry point itself."""
import json
import re
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOG_PATH = ROOT / ".tmp" / "logs" / "run.log"


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug or "topic"


def log_event(stage: str, status: str, slug: str = "", **details) -> None:
    """Append a structured JSON-lines entry to .tmp/logs/run.log."""
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "stage": stage,
        "status": status,
        "slug": slug,
        **details,
    }
    with LOG_PATH.open("a") as f:
        f.write(json.dumps(entry) + "\n")
