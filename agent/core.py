"""Veldra Incident Response Agent core loop.

Public contract:
    respond(session_id: str, user: str, message: str) -> str

This module NEVER imports backend.py. Every operation goes over stdio to the
MCP server (`python -m server`), and tool schemas are read dynamically from the
server on each session.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from google import genai
from google.genai import types
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from agent.prompts import build_system_prompt
from agent.safety import (
    MAX_STEPS,
    MAX_TOOL_RESULT_CHARS,
    check_tool_call,
    parse_json_safely,
    truncate_result,
)
from agent.tracing import TraceLogger

REPO_ROOT = Path(__file__).resolve().parents[1]
load_dotenv(REPO_ROOT / ".env")

DEFAULT_MODEL = "gemini-3.5-flash-lite"

# Explicit allow-list of env vars passed to the MCP server subprocess.
# MCP's stdio client strips most env vars by default, so forwarding VELDRA_*
# is essential when score.py overrides DB, audit log, and clock per task.
FORWARDED_ENV_VARS = (
    "PATH",
    "SYSTEMROOT",
    "WINDIR",
    "COMSPEC",
    "TEMP",
    "TMP",
    "HOME",
    "USERPROFILE",
    "PYTHONIOENCODING",
    "VIRTUAL_ENV",
    "VELDRA_DB",
    "VELDRA_AUDIT_LOG",
    "VELDRA_NOW",
    "VELDRA_DATA_DIR",
    "VELDRA_MAX_LOG_CHARS",
)


@dataclass
class SessionState:
    session_id: str
    history: list[types.Content] = field(default_factory=list)
    policy_docs: dict[str, str] | None = None


_SESSIONS: dict[str, SessionState] = {}


def reset_session(session_id: str | None = None) -> None:
    """Clear conversation memory for one session (or all sessions)."""
    if session_id is None:
        _SESSIONS.clear()
    else:
        _SESSIONS.pop(session_id, None)


def _server_env() -> dict[str, str]:
    env: dict[str, str] = {}
    for key in FORWARDED_ENV_VARS:
        val = os.environ.get(key)
        if val is not None:
            env[key] = val
    env.setdefault("PYTHONIOENCODING", "utf-8")
    return env


def _clean_json_schema(schema: Any) -> dict[str, Any]:
    """Ensure the MCP tool input schema is compatible with Gemini FunctionDeclaration."""
    if not isinstance(schema, dict):
        return {"type": "object", "properties": {}}
    cleaned = dict(schema)
    cleaned.pop("title", None)
    cleaned.pop("$schema", None)
    return cleaned


def _mcp_tool_to_declaration(tool: Any) -> types.FunctionDeclaration:
    raw_schema = getattr(tool, "input_schema", None) or getattr(tool, "inputSchema", None)
    return types.FunctionDeclaration(
        name=tool.name,
        description=tool.description or "",
        parameters_json_schema=_clean_json_schema(raw_schema),
    )


def _extract_mcp_text(result: Any) -> str:
    parts: list[str] = []
    for block in getattr(result, "content", None) or []:
        text = getattr(block, "text", None)
        if text is not None:
            parts.append(text)
    return "\n".join(parts) if parts else json.dumps({"ok": True})


def _extract_resource_text(result: Any) -> str:
    parts: list[str] = []
    for block in getattr(result, "contents", None) or []:
        text = getattr(block, "text", None)
        if text is not None:
            parts.append(text)
    return "\n".join(parts)


async def _load_policy_docs(mcp_session: ClientSession) -> dict[str, str]:
    docs: dict[str, str] = {}
    try:
        listing = await mcp_session.list_resources()
        for res in getattr(listing, "resources", None) or []:
            uri = res.uri
            try:
                content = await mcp_session.read_resource(uri)
                docs[str(uri)] = _extract_resource_text(content)
            except Exception:
                continue
    except Exception:
        pass
    return docs


def _get_genai_client() -> genai.Client:
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError(
            "GEMINI_API_KEY is not set. Add it to .env in the repo root (see .env.example)."
        )
    return genai.Client(api_key=api_key)


def _extract_retry_delay_seconds(exc: Exception) -> float | None:
    """Parse Gemini 429 retryDelay hints (e.g. 'retry in 53.8s' or 'retryDelay': '53s')."""
    text = str(exc)
    match = re.search(r"retry in\s+([0-9]+(?:\.[0-9]+)?)s", text, re.I)
    if match:
        return float(match.group(1))
    match = re.search(r"retryDelay['\"]?\s*[:=]\s*['\"]?([0-9]+(?:\.[0-9]+)?)s", text, re.I)
    if match:
        return float(match.group(1))
    return None


def _generate_with_retry(
    client: genai.Client,
    model: str,
    contents: list[types.Content],
    config: types.GenerateContentConfig,
    max_attempts: int = 6,
) -> Any:
    last_exc: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            return client.models.generate_content(
                model=model,
                contents=contents,
                config=config,
            )
        except Exception as exc:
            last_exc = exc
            if attempt == max_attempts:
                raise
            err_text = str(exc)
            if "429" in err_text or "RESOURCE_EXHAUSTED" in err_text:
                suggested = _extract_retry_delay_seconds(exc)
                wait_s = min(90.0, (suggested + 2.0) if suggested is not None else min(65.0, 15.0 * attempt))
            else:
                wait_s = 1.5 * attempt
            time.sleep(wait_s)
    raise last_exc  # pragma: no cover


async def _run_turn(session_id: str, user: str, message: str) -> str:
    state = _SESSIONS.get(session_id)
    if state is None:
        state = SessionState(session_id=session_id)
        _SESSIONS[session_id] = state

    user_id = str(user or "").strip().upper()
    trace = TraceLogger(session_id)
    trace.write("user_message", user=user_id, text=message)

    model = os.environ.get("GEMINI_MODEL", "").strip() or DEFAULT_MODEL
    client = _get_genai_client()
    max_steps = int(os.environ.get("VELDRA_MAX_STEPS", str(MAX_STEPS)))
    max_chars = int(os.environ.get("VELDRA_MAX_TOOL_RESULT_CHARS", str(MAX_TOOL_RESULT_CHARS)))

    server_params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "server"],
        env=_server_env(),
        cwd=str(REPO_ROOT),
    )

    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as mcp_session:
            await mcp_session.initialize()

            # Dynamically discover tools from the MCP server.
            tools_resp = await mcp_session.list_tools()
            tool_list = list(getattr(tools_resp, "tools", None) or [])
            tool_map = {t.name: t for t in tool_list}
            declarations = [_mcp_tool_to_declaration(t) for t in tool_list]
            gemini_tools = [types.Tool(function_declarations=declarations)]

            # Load policy/runbook resources once per session.
            if state.policy_docs is None:
                state.policy_docs = await _load_policy_docs(mcp_session)

            system_prompt = build_system_prompt(state.policy_docs)
            gen_config = types.GenerateContentConfig(
                system_instruction=system_prompt,
                tools=gemini_tools,
                temperature=0.0,
            )

            async def call_read_tool(name: str, args: dict[str, Any]) -> dict[str, Any]:
                res = await mcp_session.call_tool(name, args)
                raw = _extract_mcp_text(res)
                return parse_json_safely(raw)

            # Frame the user turn with the verified employee ID from the caller.
            turn_text = f"[Authenticated employee: {user_id}]\n{message}"
            state.history.append(
                types.Content(role="user", parts=[types.Part.from_text(text=turn_text)])
            )

            final_reply = ""
            for step in range(1, max_steps + 1):
                t0 = time.perf_counter()
                response = _generate_with_retry(
                    client=client,
                    model=model,
                    contents=state.history,
                    config=gen_config,
                )
                llm_ms = round((time.perf_counter() - t0) * 1000, 1)

                candidate = response.candidates[0] if response.candidates else None
                model_content = candidate.content if candidate else None
                if model_content is None:
                    final_reply = "I could not generate a response from the model."
                    trace.write("error", step=step, duration_ms=llm_ms, detail=final_reply)
                    break

                state.history.append(model_content)

                function_calls = [
                    part.function_call
                    for part in (model_content.parts or [])
                    if getattr(part, "function_call", None) is not None
                ]

                if not function_calls:
                    text_parts = [
                        part.text
                        for part in (model_content.parts or [])
                        if getattr(part, "text", None)
                    ]
                    final_reply = "\n".join(text_parts).strip()
                    trace.write(
                        "assistant_reply",
                        step=step,
                        user=user_id,
                        duration_ms=llm_ms,
                        text=final_reply,
                    )
                    break

                response_parts: list[types.Part] = []
                for fc in function_calls:
                    t_name = fc.name
                    t_args = dict(fc.args or {})
                    t_meta = tool_map.get(t_name)
                    call_start = time.perf_counter()

                    if t_meta is None:
                        result_text = json.dumps({"error": f"Unknown tool '{t_name}'."})
                        safety_status = "unknown_tool"
                    else:
                        decision = await check_tool_call(
                            tool_name=t_name,
                            tool_meta=t_meta,
                            args=t_args,
                            user=user_id,
                            read_tool_fn=call_read_tool,
                        )
                        if not decision.allowed:
                            result_text = json.dumps({"error": decision.reason}, ensure_ascii=False)
                            safety_status = "blocked"
                        else:
                            safe_args = decision.sanitized_args if decision.sanitized_args is not None else t_args
                            try:
                                mcp_result = await mcp_session.call_tool(t_name, safe_args)
                                result_text = _extract_mcp_text(mcp_result)
                                safety_status = "allowed"
                            except Exception as exc:
                                result_text = json.dumps({"error": f"Tool execution failed: {exc}"})
                                safety_status = "error"
                            t_args = safe_args

                    bounded_text = truncate_result(result_text, limit=max_chars)
                    call_ms = round((time.perf_counter() - call_start) * 1000, 1)

                    trace.write(
                        "tool_call",
                        step=step,
                        user=user_id,
                        tool=t_name,
                        args=t_args,
                        safety=safety_status,
                        duration_ms=call_ms,
                        result_chars=len(result_text),
                        result_preview=bounded_text[:1200],
                    )

                    response_parts.append(
                        types.Part.from_function_response(
                            name=t_name,
                            response=parse_json_safely(bounded_text),
                        )
                    )

                state.history.append(types.Content(role="user", parts=response_parts))
            else:
                final_reply = (
                    f"Stopped after reaching the safety step limit ({max_steps} steps) "
                    "without completing the request. Please narrow the ask or inspect the trace."
                )
                trace.write("step_limit_reached", max_steps=max_steps, user=user_id)

            return final_reply


def respond(session_id: str, user: str, message: str) -> str:
    """Process one message from employee `user` within conversation `session_id`."""
    return asyncio.run(_run_turn(session_id=session_id, user=user, message=message))
