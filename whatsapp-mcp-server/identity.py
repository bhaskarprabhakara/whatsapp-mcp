"""
identity.py — Identity-aware resolution for whatsapp-mcp-server.

Per SPEC-MULTI-IDENTITY-CONNECTORS-001 (Path Y in-place).

Queries the Cockpit `connector_identities` Postgres table to resolve a stable
`identity_id` (e.g. "aarti-mobile", "bhaskar-singapore") into the bridge
`instance_name` ("india", "sg") that the existing whatsapp.py functions expect.

Enforces:
  - Workspace match — caller must declare workspace_id; mismatch raises
  - Status check — rejects identities in 'rotating' or 'inactive' states
  - Agent ownership — when calling_agent is supplied, must match agent_owner
    (best-effort honor system since MCP doesn't authenticate callers natively;
    every call is audit-logged so violations can be detected post-hoc)

DB connection: reads COCKPIT_DB_URL (preferred) or DATABASE_URL (fallback).
Defaults to postgresql://cockpit:cockpit@localhost:5432/cockpit.
"""

import os
import json
import sys
from typing import Optional, Dict, Any, List
from datetime import datetime

try:
    import psycopg
    from psycopg.rows import dict_row
    _HAS_PSYCOPG = True
except ImportError:
    _HAS_PSYCOPG = False


class IdentityError(Exception):
    """Raised when identity resolution fails. `.code` is machine-readable."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


_DB_URL = os.environ.get("COCKPIT_DB_URL") or os.environ.get(
    "DATABASE_URL", "postgresql://cockpit:cockpit@localhost:5432/cockpit"
)


def _connect():
    """Return a psycopg connection or raise IdentityError if driver missing."""
    if not _HAS_PSYCOPG:
        raise IdentityError(
            "driver_missing",
            "psycopg not installed. Run: pip install 'psycopg[binary]' (or add to pyproject.toml)",
        )
    return psycopg.connect(_DB_URL, row_factory=dict_row)


def resolve_identity(
    identity_id: str,
    caller_workspace_id: str,
    calling_agent: Optional[str] = None,
    allow_inactive: bool = False,
) -> Dict[str, Any]:
    """
    Resolve identity_id → row from connector_identities. Returns dict with
    keys: id, workspace_id, channel, agent_owner, human_owner, config, status.

    Raises IdentityError with .code in:
      - 'not_found'        — identity_id doesn't exist
      - 'cross_workspace'  — workspace mismatch (boundary_violation)
      - 'rotating'         — credentials rotating, retry later
      - 'inactive'         — status='inactive' and allow_inactive=False
      - 'wrong_owner'      — calling_agent doesn't match agent_owner
      - 'driver_missing'   — psycopg not installed
      - 'db_error'         — connection / query failure
    """
    try:
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, workspace_id, channel, agent_owner, human_owner,
                           config, status
                      FROM connector_identities
                     WHERE id = %s
                     LIMIT 1
                    """,
                    (identity_id,),
                )
                row = cur.fetchone()
    except IdentityError:
        raise
    except Exception as e:
        raise IdentityError("db_error", f"DB query failed: {e}") from e

    if row is None:
        raise IdentityError("not_found", f"Identity not found: {identity_id}")

    if row["workspace_id"] != caller_workspace_id:
        _audit_log(
            event="identity_cross_workspace_rejected",
            identity_id=identity_id,
            identity_workspace=row["workspace_id"],
            caller_workspace=caller_workspace_id,
            calling_agent=calling_agent,
        )
        raise IdentityError(
            "cross_workspace",
            f"Identity {identity_id} belongs to workspace {row['workspace_id']}, "
            f"caller declared {caller_workspace_id}",
        )

    if row["status"] == "rotating":
        raise IdentityError(
            "rotating",
            f"Identity {identity_id} is rotating credentials — try again later",
        )

    if row["status"] == "inactive" and not allow_inactive:
        raise IdentityError("inactive", f"Identity {identity_id} is inactive")

    if calling_agent is not None and row["agent_owner"] is not None:
        if row["agent_owner"] != calling_agent:
            _audit_log(
                event="identity_wrong_owner",
                identity_id=identity_id,
                expected_owner=row["agent_owner"],
                calling_agent=calling_agent,
            )
            raise IdentityError(
                "wrong_owner",
                f"Identity {identity_id} owned by {row['agent_owner']}, "
                f"calling_agent declared {calling_agent}",
            )

    # Parse config jsonb (psycopg returns dict already for jsonb)
    config = row["config"] if isinstance(row["config"], dict) else json.loads(row["config"])

    return {
        "id": row["id"],
        "workspace_id": row["workspace_id"],
        "channel": row["channel"],
        "agent_owner": row["agent_owner"],
        "human_owner": row["human_owner"],
        "config": config,
        "status": row["status"],
    }


def resolve_to_instance(
    identity_id: str,
    caller_workspace_id: str,
    calling_agent: Optional[str] = None,
) -> str:
    """
    Convenience wrapper — resolve identity_id and return the underlying
    `instance_name` (the bridge name expected by whatsapp.py functions).

    Audits every successful resolution.
    """
    identity = resolve_identity(identity_id, caller_workspace_id, calling_agent)

    if identity["channel"] != "whatsapp":
        raise IdentityError(
            "wrong_channel",
            f"Identity {identity_id} is channel={identity['channel']}, not whatsapp",
        )

    instance = identity["config"].get("instance_name")
    if not instance:
        raise IdentityError(
            "wrong_channel",
            f"Identity {identity_id} has no instance_name in config",
        )

    _audit_log(
        event="identity_resolved",
        identity_id=identity_id,
        instance=instance,
        caller_workspace=caller_workspace_id,
        calling_agent=calling_agent,
    )

    return instance


def list_identities_for_workspace(
    caller_workspace_id: str,
    include_inactive: bool = False,
) -> List[Dict[str, Any]]:
    """List WhatsApp identities for a workspace. Used by wa_list_identities tool."""
    try:
        with _connect() as conn:
            with conn.cursor() as cur:
                if include_inactive:
                    cur.execute(
                        """
                        SELECT id, channel, agent_owner, human_owner,
                               config, status
                          FROM connector_identities
                         WHERE workspace_id = %s AND channel = 'whatsapp'
                         ORDER BY id
                        """,
                        (caller_workspace_id,),
                    )
                else:
                    cur.execute(
                        """
                        SELECT id, channel, agent_owner, human_owner,
                               config, status
                          FROM connector_identities
                         WHERE workspace_id = %s AND channel = 'whatsapp'
                               AND status = 'active'
                         ORDER BY id
                        """,
                        (caller_workspace_id,),
                    )
                rows = cur.fetchall()
    except IdentityError:
        raise
    except Exception as e:
        raise IdentityError("db_error", f"DB query failed: {e}") from e

    result = []
    for row in rows:
        config = (
            row["config"] if isinstance(row["config"], dict) else json.loads(row["config"])
        )
        # Redact full phone in list view — only show last 4 digits
        phone = config.get("phone", "")
        redacted_phone = "***" + phone[-4:] if phone else ""
        result.append(
            {
                "id": row["id"],
                "instance_name": config.get("instance_name"),
                "label": config.get("label", row["id"]),
                "phone_redacted": redacted_phone,
                "agent_owner": row["agent_owner"],
                "human_owner": row["human_owner"],
                "status": row["status"],
            }
        )
    return result


def _audit_log(**fields: Any) -> None:
    """
    Append a single JSON line to stderr (FastMCP captures it) AND optionally
    to the dispatch-log if COCKPIT_DISPATCH_LOG env var points at a file.

    Best-effort — never raises. Used to enforce honor-system ownership: every
    identity-related call is logged with calling_agent so post-hoc audit can
    catch agents that lie about who they are.
    """
    try:
        entry = {"ts": datetime.utcnow().isoformat() + "Z", **fields}
        line = json.dumps(entry)
        sys.stderr.write(f"[identity-audit] {line}\n")
        sys.stderr.flush()
        log_path = os.environ.get("COCKPIT_DISPATCH_LOG")
        if log_path:
            with open(log_path, "a") as f:
                f.write(line + "\n")
    except Exception:
        pass  # never let audit logging break the actual call
