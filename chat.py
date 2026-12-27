#!/usr/bin/env python3
"""Interactive terminal chat for the Veldra Incident Response Agent.

Usage:
    python chat.py --user E1071
    python chat.py --user E1071 --session my-debug-session
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys

from agent.core import reset_session, respond
from agent.tracing import TraceLogger


def _default_session_id() -> str:
    return "chat-" + dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d-%H%M%S")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Chat interactively with the Veldra Incident Response Agent."
    )
    parser.add_argument(
        "--user",
        required=True,
        help="Employee ID of the person sending messages (e.g. E1071).",
    )
    parser.add_argument(
        "--session",
        default=None,
        help="Optional conversation session ID (defaults to a timestamped ID).",
    )
    args = parser.parse_args(argv)

    user_id = args.user.strip().upper()
    session_id = args.session or _default_session_id()
    trace_path = TraceLogger(session_id).path

    print("Veldra Incident Response Agent")
    print(f"  User:    {user_id}")
    print(f"  Session: {session_id}")
    print(f"  Trace:   {trace_path}")
    print("Type /new to start a fresh session, or /exit to quit.\n")

    while True:
        try:
            text = input(f"{user_id}> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nExiting.")
            break

        if not text:
            continue
        if text.lower() in ("/exit", "/quit", "exit", "quit"):
            print("Exiting.")
            break
        if text.lower() == "/new":
            reset_session(session_id)
            session_id = _default_session_id()
            trace_path = TraceLogger(session_id).path
            print(f"\nStarted new session: {session_id}")
            print(f"  Trace: {trace_path}\n")
            continue

        try:
            reply = respond(session_id, user_id, text)
            print(f"\nAgent> {reply}\n")
        except BaseException as exc:
            while hasattr(exc, "exceptions") and exc.exceptions:
                exc = exc.exceptions[0]
            print(f"\n[Error] {type(exc).__name__}: {exc}\n", file=sys.stderr)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
