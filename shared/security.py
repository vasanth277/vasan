"""Security, authentication, path sandboxing, and audit logging for NOVA JARVIS."""

from __future__ import annotations

import hmac
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, Optional

from fastapi import Header, HTTPException, Request, status

from shared.commands import ActionRiskLevel

SENSITIVE_TOOLS = {
    "delete_file",
    "send_message",
    "install_software",
    "initiate_call",
    "financial_transaction",
    "lock_screen",
}


def verify_token_value(provided: Optional[str], expected: str) -> bool:
    """Constant-time token comparison."""
    if not provided or not expected:
        return False
    return hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8"))


async def require_auth(
    request: Request,
    x_nova_token: Optional[str] = Header(default=None, alias="X-NOVA-Token"),
    authorization: Optional[str] = Header(default=None, alias="Authorization"),
) -> str:
    """FastAPI dependency enforcing local/device authentication."""
    expected_token: str = request.app.state.config.auth_token
    candidate = x_nova_token
    if not candidate and authorization and authorization.lower().startswith("bearer "):
        candidate = authorization[7:].strip()

    if not verify_token_value(candidate, expected_token):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing NOVA authentication token.",
        )
    return candidate  # type: ignore[return-value]


def classify_tool_risk(tool_name: str) -> ActionRiskLevel:
    """Return whether a tool requires explicit user confirmation."""
    if tool_name in SENSITIVE_TOOLS:
        return ActionRiskLevel.CONFIRM_REQUIRED
    return ActionRiskLevel.SAFE


def is_path_approved(target_path: str | Path, approved_dirs: Iterable[Path]) -> bool:
    """Check whether target_path resolves inside one of the approved directories."""
    try:
        resolved_target = Path(target_path).expanduser().resolve()
    except (OSError, RuntimeError, ValueError):
        return False

    for allowed in approved_dirs:
        try:
            resolved_allowed = allowed.expanduser().resolve()
            if resolved_target == resolved_allowed or resolved_target.is_relative_to(resolved_allowed):
                return True
        except (OSError, RuntimeError, ValueError):
            continue
    return False


def write_audit_log(
    log_path: Path,
    *,
    event: str,
    session_id: str,
    tool_name: Optional[str] = None,
    status_value: str = "ok",
    verified: Optional[bool] = None,
    details: Optional[Dict[str, Any]] = None,
) -> None:
    """Append a structured JSON line to the local security audit log."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "event": event,
        "session_id": session_id,
        "tool_name": tool_name,
        "status": status_value,
        "verified": verified,
        "details": details or {},
    }
    with log_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")
