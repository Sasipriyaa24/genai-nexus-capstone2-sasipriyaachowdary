#!/usr/bin/env python3
"""Batch task runner compatible with Veldra's data/score.py.

Usage:
    python run_tasks.py <tasks.json> <results.json>

Each task in <tasks.json> must have:
    {"id": "...", "messages": [{"user": "E1071", "text": "..."}, ...]}
Extra fields (e.g. setup, checks, expected) are ignored.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from agent.core import reset_session, respond


def run_tasks_file(tasks_path: Path, results_path: Path) -> None:
    tasks = json.loads(tasks_path.read_text(encoding="utf-8"))
    results: list[dict] = []

    for task in tasks:
        task_id = str(task["id"])
        reset_session(task_id)
        replies = [
            respond(task_id, msg["user"], msg["text"])
            for msg in task["messages"]
        ]
        results.append({"id": task_id, "replies": replies})

    results_path.parent.mkdir(parents=True, exist_ok=True)
    results_path.write_text(
        json.dumps(results, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if len(args) != 2:
        print("Usage: python run_tasks.py <tasks.json> <results.json>", file=sys.stderr)
        return 2

    run_tasks_file(Path(args[0]), Path(args[1]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
