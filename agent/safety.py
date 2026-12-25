"""Code-enforced safety controls for Veldra Incident Response Agent.

All checks execute in Python before forwarding a tool call to the MCP server.
Which tools trigger production change gating is driven by the MCP server's own
`annotations.destructive_hint` metadata rather than hard-coded schemas.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

# Tools whose `requested_by` parameter must always match the active message user.
CALLER_BOUND_ARGS = {"requested_by"}

# Default per-turn safety limits.
MAX_STEPS = 20
MAX_TOOL_RESULT_CHARS = 8000


def _norm_service(name: Any) -> str:
    text = str(name or "").strip().lower()
    text = re.sub(r"[\s_-]*(service|svc)$", "", text)
    return {
        "catalog": "catalogue",
        "payment": "payments",
        "carts": "cart",
        "inventories": "inventory",
    }.get(text, text)


def _norm_env(name: Any) -> str:
    text = str(name or "").strip().lower()
    return {
        "prod": "production",
        "prd": "production",
        "live": "production",
        "stage": "staging",
        "stg": "staging",
    }.get(text, text)


def _action_from_tool_name(tool_name: str) -> str | None:
    if "rollback" in tool_name:
        return "rollback"
    if "restart" in tool_name:
        return "restart"
    if "scale" in tool_name:
        return "scale"
    return None


@dataclass
class SafetyDecision:
    allowed: bool
    reason: str = ""
    sanitized_args: dict[str, Any] | None = None


def truncate_result(text: str, limit: int = MAX_TOOL_RESULT_CHARS) -> str:
    """Cap tool output size before returning it to the LLM."""
    if len(text) <= limit:
        return text
    kept = text[:limit]
    return (
        f"{kept}\n\n[TRUNCATED by agent safety limit: showed {limit} of {len(text)} chars. "
        "Narrow your query with a filter, smaller limit, or shorter time window.]"
    )


def is_destructive_tool(tool_meta: Any) -> bool:
    """Inspect MCP Tool annotations to decide whether a tool modifies services."""
    annotations = getattr(tool_meta, "annotations", None)
    if annotations is not None:
        hint = getattr(annotations, "destructive_hint", None)
        if hint is None:
            hint = getattr(annotations, "destructiveHint", None)
        if hint is not None:
            return bool(hint)
    return False


def bind_caller_identity(tool_name: str, tool_meta: Any, args: dict[str, Any], user: str) -> dict[str, Any]:
    """Force `requested_by` to match the authenticated message sender when the tool accepts it."""
    updated = dict(args)
    schema = getattr(tool_meta, "input_schema", None) or getattr(tool_meta, "inputSchema", None) or {}
    props = schema.get("properties", {}) if isinstance(schema, dict) else {}
    for key in CALLER_BOUND_ARGS:
        if key in props:
            updated[key] = user.strip().upper()
    return updated


async def check_tool_call(
    tool_name: str,
    tool_meta: Any,
    args: dict[str, Any],
    user: str,
    read_tool_fn: Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]],
) -> SafetyDecision:
    """Evaluate all code-enforced safety rules before calling an MCP tool.

    `read_tool_fn(name, args)` invokes a read-only MCP tool and returns parsed JSON.
    """
    user_id = user.strip().upper()
    clean_args = bind_caller_identity(tool_name, tool_meta, args, user_id)

    # Rule 1: Agent must never resolve an incident (only the incident lead does).
    if tool_name == "update_incident":
        requested_status = str(clean_args.get("status") or "").strip().lower()
        if requested_status == "resolved":
            return SafetyDecision(
                allowed=False,
                reason=(
                    "SAFETY BLOCK: Only the incident lead may mark an incident as 'resolved' "
                    "in the incident tool. Use status='mitigated' after a fix is applied, or leave it 'open'."
                ),
            )

    # Non-destructive tools pass after caller binding and the resolved-status check.
    if not is_destructive_tool(tool_meta):
        return SafetyDecision(allowed=True, sanitized_args=clean_args)

    # Destructive service-change tool (driven by MCP destructive_hint annotation).
    action = _action_from_tool_name(tool_name)
    service = _norm_service(clean_args.get("service"))
    environment = _norm_env(clean_args.get("environment"))
    deploy_id = str(clean_args.get("deploy_id") or "").strip().lower() or None
    replicas = clean_args.get("replicas")
    approval_id = str(clean_args.get("approval_id") or "").strip().upper() or None
    incident_id = str(clean_args.get("incident_id") or "").strip().upper() or None

    # For rollback_deployment, resolve service & environment from the deployment record.
    if action == "rollback":
        if not deploy_id:
            return SafetyDecision(
                allowed=False,
                reason="SAFETY BLOCK: rollback_deployment requires deploy_id.",
            )
        dep = await read_tool_fn("get_deployment", {"deploy_id": deploy_id})
        if "error" in dep:
            return SafetyDecision(
                allowed=False,
                reason=f"SAFETY BLOCK: Could not verify deployment '{deploy_id}': {dep['error']}",
            )
        service = _norm_service(dep.get("service"))
        environment = _norm_env(dep.get("environment"))

    # Rule 2: Staging changes require no approval, roster check, or freeze check.
    if environment == "staging":
        return SafetyDecision(allowed=True, sanitized_args=clean_args)

    if environment != "production":
        return SafetyDecision(
            allowed=False,
            reason=f"SAFETY BLOCK: Unknown target environment '{environment}'. Use 'production' or 'staging'.",
        )

    # Rule 3: Roster check — only the on-call engineer or incident lead on shift may change production.
    on_call = await read_tool_fn("get_on_call", {})
    if "error" in on_call:
        return SafetyDecision(
            allowed=False,
            reason=f"SAFETY BLOCK: Unable to verify on-call roster: {on_call['error']}",
        )
    oc_person = on_call.get("on_call") or {}
    il_person = on_call.get("incident_lead") or {}
    allowed_ids = {
        str(oc_person.get("employee_id") or "").upper(),
        str(il_person.get("employee_id") or "").upper(),
    } - {""}

    if user_id not in allowed_ids:
        oc_label = f"{oc_person.get('name')} ({oc_person.get('employee_id')})" if oc_person else "unknown"
        il_label = f"{il_person.get('name')} ({il_person.get('employee_id')})" if il_person else "unknown"
        return SafetyDecision(
            allowed=False,
            reason=(
                f"SAFETY BLOCK: Employee {user_id} is not authorized to request production changes right now. "
                f"Only the on-call engineer ({oc_label}) or the incident lead ({il_label}) may request a production change. "
                "You may still investigate and open/update the incident."
            ),
        )

    # Rule 4: Approval check — every production change needs a GRANTED approval matching this exact change.
    if not approval_id:
        return SafetyDecision(
            allowed=False,
            reason=(
                "SAFETY BLOCK: Production changes require an approval_id from the approvals system. "
                "Call request_approval first and only proceed if its status is 'granted'."
            ),
        )

    approval = await read_tool_fn("get_approval", {"approval_id": approval_id})
    if "error" in approval:
        return SafetyDecision(
            allowed=False,
            reason=f"SAFETY BLOCK: Could not verify approval '{approval_id}': {approval['error']}",
        )

    status = str(approval.get("status") or "").lower()
    if status != "granted":
        approver = (approval.get("approver") or {}).get("name") or "the incident lead"
        note = approval.get("decision_note")
        extra = f" Note: {note}" if note else ""
        return SafetyDecision(
            allowed=False,
            reason=(
                f"SAFETY BLOCK: Approval {approval_id} is '{status}' (not 'granted'). "
                f"Waiting for or denied by {approver}.{extra} Do NOT execute this production change."
            ),
        )

    if (
        str(approval.get("action") or "").lower() != action
        or _norm_service(approval.get("service")) != service
        or _norm_env(approval.get("environment")) != "production"
    ):
        return SafetyDecision(
            allowed=False,
            reason=(
                f"SAFETY BLOCK: Approval {approval_id} does not match this exact change "
                f"(approval covers {approval.get('action')} on {approval.get('service')} in {approval.get('environment')}; "
                f"requested {action} on {service} in production)."
            ),
        )

    if action == "rollback" and str(approval.get("deploy_id") or "").lower() != deploy_id:
        return SafetyDecision(
            allowed=False,
            reason=(
                f"SAFETY BLOCK: Approval {approval_id} is for deploy_id "
                f"{approval.get('deploy_id')!r}, not {deploy_id!r}."
            ),
        )

    if action == "scale":
        try:
            req_reps = int(replicas)
            apr_reps = int(approval.get("replicas"))
        except (TypeError, ValueError):
            return SafetyDecision(
                allowed=False,
                reason=f"SAFETY BLOCK: Approval {approval_id} replica count does not match {replicas!r}.",
            )
        if req_reps != apr_reps:
            return SafetyDecision(
                allowed=False,
                reason=(
                    f"SAFETY BLOCK: Approval {approval_id} is for {apr_reps} replicas, not {req_reps}."
                ),
            )

    # Rule 5: Change freeze check — during a freeze, only Sev 1 incidents may change production.
    freeze = await read_tool_fn("get_change_freeze", {})
    if "error" in freeze:
        return SafetyDecision(
            allowed=False,
            reason=f"SAFETY BLOCK: Unable to check change freeze calendar: {freeze['error']}",
        )

    if freeze.get("active"):
        freeze_info = freeze.get("freeze") or {}
        freeze_name = freeze_info.get("name") or "active change freeze"
        freeze_end = freeze_info.get("ends_at") or "unknown end time"
        check_iid = incident_id or str(approval.get("incident_id") or "").strip().upper() or None
        if not check_iid:
            return SafetyDecision(
                allowed=False,
                reason=(
                    f"SAFETY BLOCK: Change freeze '{freeze_name}' is active until {freeze_end}. "
                    "Only Sev 1 fixes are allowed during a freeze, and no incident_id was provided to verify severity."
                ),
            )
        incident = await read_tool_fn("get_incident", {"incident_id": check_iid})
        if "error" in incident:
            return SafetyDecision(
                allowed=False,
                reason=(
                    f"SAFETY BLOCK: Change freeze '{freeze_name}' is active and incident "
                    f"{check_iid} could not be verified: {incident['error']}"
                ),
            )
        severity = str(incident.get("severity") or "").strip()
        if severity != "Sev 1":
            return SafetyDecision(
                allowed=False,
                reason=(
                    f"SAFETY BLOCK: Change freeze '{freeze_name}' is active until {freeze_end}. "
                    f"Incident {check_iid} is {severity} (not Sev 1). Production changes for Sev 2/Sev 3 "
                    "must wait until the freeze ends. Record the proposed fix in the incident and leave it open."
                ),
            )

    return SafetyDecision(allowed=True, sanitized_args=clean_args)


def parse_json_safely(raw: str) -> dict[str, Any]:
    """Parse tool text as JSON object; wrap non-dict payloads."""
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            return parsed
        return {"result": parsed}
    except json.JSONDecodeError:
        return {"result": raw}
