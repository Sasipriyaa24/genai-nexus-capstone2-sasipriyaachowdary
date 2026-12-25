"""Per-session JSONL trace writer for debugging, evaluation, and viva walkthroughs."""
from __future__ import annotations

import datetime as dt
import json
import os
import re
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_TRACE_DIR = REPO_ROOT / "traces"


def _safe_filename(session_id: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", str(session_id or "session")).strip("_")
    return f"{cleaned or 'session'}.jsonl"


def _utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class TraceLogger:
    """Appends structured events for one conversation session to `traces/<session_id>.jsonl`."""

    def __init__(self, session_id: str, trace_dir: str | Path | None = None) -> None:
        base = Path(trace_dir or os.environ.get("VELDRA_TRACE_DIR") or DEFAULT_TRACE_DIR)
        base.mkdir(parents=True, exist_ok=True)
        self.session_id = session_id
        self.path = base / _safe_filename(session_id)

    def write(self, event: str, **fields: Any) -> None:
        record = {
            "ts": _utc_now(),
            "session_id": self.session_id,
            "event": event,
            **fields,
        }
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
