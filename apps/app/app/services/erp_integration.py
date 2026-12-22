from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
from collections import defaultdict, deque
from datetime import UTC, datetime, timedelta
from typing import Any

import psycopg
from psycopg.rows import dict_row

from app.core.settings import get_settings
from app.services.call_logs import (
    update_callback_followup,
    visible_cdr_condition,
)
from app.services.live_events import live_event_hub

MAX_ERP_CLIENTS = 10
SIGNED_URL_TTL_SECONDS = 300
SNAPSHOT_STALE_SECONDS = 15
_LAST_USED_WRITE_INTERVAL = 60.0

_rate_lock = threading.Lock()
_rate_buckets: dict[int, deque[float]] = defaultdict(deque)
_last_used_cache: dict[int, float] = {}

_worker_lock = threading.Lock()
_worker_started = False
_worker_stop_event = threading.Event()


def ensure_erp_schema(connection: psycopg.Connection) -> None:
    ddl = """
    CREATE TABLE IF NOT EXISTS erp_api_clients (
        id BIGSERIAL PRIMARY KEY,
        name VARCHAR(120) NOT NULL UNIQUE,
        username VARCHAR(80) NOT NULL UNIQUE,
        key_hash VARCHAR(64) NOT NULL UNIQUE,
        key_prefix VARCHAR(16) NOT NULL,
        key_plain TEXT NULL,
        enabled BOOLEAN NOT NULL DEFAULT TRUE,
        expires_at TIMESTAMPTZ NULL,
        group_id BIGINT NULL REFERENCES user_groups(id) ON DELETE SET NULL,
        allowed_supervisor_extensions TEXT NOT NULL DEFAULT '',
        rate_limit_per_minute INTEGER NOT NULL DEFAULT 120,
        last_used_at TIMESTAMPTZ NULL,
        last_used_ip VARCHAR(64) NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
    );

    CREATE TABLE IF NOT EXISTS erp_missed_calls (
        linkedid VARCHAR(80) PRIMARY KEY,
        caller VARCHAR(80) NOT NULL,
        normalized_caller VARCHAR(80) NOT NULL,
        queue_or_ext VARCHAR(80) NOT NULL DEFAULT '',
        missed_reason VARCHAR(40) NOT NULL DEFAULT 'no_answer',
        attempts INTEGER NOT NULL DEFAULT 1,
        first_missed_at TIMESTAMPTZ NOT NULL,
        last_missed_at TIMESTAMPTZ NOT NULL,
        wait_seconds_last INTEGER NOT NULL DEFAULT 0,
        priority VARCHAR(16) NOT NULL DEFAULT 'normal',
        status VARCHAR(20) NOT NULL DEFAULT 'pending',
        claimed_by_ext VARCHAR(32) NULL,
        claimed_at TIMESTAMPTZ NULL,
        resolved_by_ext VARCHAR(32) NULL,
        resolved_at TIMESTAMPTZ NULL,
        resolution_source VARCHAR(32) NULL,
        resolved_call_linkedid VARCHAR(80) NULL,
        note TEXT NOT NULL DEFAULT '',
        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
    );

    CREATE INDEX IF NOT EXISTS idx_erp_missed_status_last ON erp_missed_calls (status, last_missed_at DESC);
    CREATE INDEX IF NOT EXISTS idx_erp_missed_updated ON erp_missed_calls (updated_at DESC, linkedid);
    CREATE INDEX IF NOT EXISTS idx_erp_missed_norm_caller ON erp_missed_calls (normalized_caller);

    CREATE TABLE IF NOT EXISTS erp_idempotency_keys (
        client_id BIGINT NOT NULL REFERENCES erp_api_clients(id) ON DELETE CASCADE,
        key VARCHAR(128) NOT NULL,
        response_status INTEGER NOT NULL,
        response_json JSONB NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        PRIMARY KEY (client_id, key)
    );

    CREATE INDEX IF NOT EXISTS idx_erp_idempotency_created ON erp_idempotency_keys (created_at);

    CREATE TABLE IF NOT EXISTS erp_sync_state (
        id SMALLINT PRIMARY KEY DEFAULT 1,
        last_cdr_id BIGINT NOT NULL DEFAULT 0,
        signing_secret VARCHAR(128) NOT NULL DEFAULT '',
        last_synced_at TIMESTAMPTZ NULL
    );

    CREATE TABLE IF NOT EXISTS erp_audit_logs (
        id BIGSERIAL PRIMARY KEY,
        client_id BIGINT NULL REFERENCES erp_api_clients(id) ON DELETE SET NULL,
        client_username VARCHAR(80) NOT NULL DEFAULT '',
        action VARCHAR(64) NOT NULL,
        target VARCHAR(160) NOT NULL DEFAULT '',
        detail JSONB NOT NULL DEFAULT '{}'::jsonb,
        ip_address VARCHAR(64) NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
    );

    CREATE INDEX IF NOT EXISTS idx_erp_audit_created ON erp_audit_logs (created_at DESC);
    """
    with connection.cursor() as cursor:
        cursor.execute(ddl)
        cursor.execute("ALTER TABLE erp_api_clients ADD COLUMN IF NOT EXISTS key_plain TEXT NULL")
        cursor.execute("UPDATE erp_api_clients SET key_plain = NULL WHERE key_plain IS NOT NULL")
        cursor.execute("ALTER TABLE erp_api_clients ADD COLUMN IF NOT EXISTS group_id BIGINT NULL REFERENCES user_groups(id) ON DELETE SET NULL")
        cursor.execute(
            """
            INSERT INTO erp_sync_state (id, last_cdr_id, signing_secret)
            VALUES (1, 0, %s)
            ON CONFLICT (id) DO NOTHING
            """,
            (secrets.token_urlsafe(48),),
        )
        cursor.execute(
            """
            UPDATE erp_sync_state
            SET signing_secret = %s
            WHERE id = 1 AND (signing_secret IS NULL OR signing_secret = '')
            """,
            (secrets.token_urlsafe(48),),
        )


def _hash_key(plain_key: str) -> str:
    return hashlib.sha256(plain_key.encode("utf-8")).hexdigest()


def _generate_api_key() -> tuple[str, str, str]:
    plain = f"omni_{secrets.token_urlsafe(32)}"
    return plain, _hash_key(plain), plain[:12]


def normalize_phone(raw: str | None) -> str:
    text = re.sub(r"[^0-9+]", "", str(raw or "").strip())
    if not text:
        return ""
    if text.startswith("+880"):
        return "0" + text[4:]
    if text.startswith("880") and len(text) >= 12:
        return "0" + text[3:]
    if text.startswith("+"):
        return text[1:]
    return text


def parse_supervisor_allowlist(raw: str | None) -> set[str]:
    if not raw:
        return set()
    return {part.strip() for part in str(raw).split(",") if part.strip() and re.fullmatch(r"\d{1,8}", part.strip())}


def list_erp_clients(connection: psycopg.Connection) -> list[dict[str, Any]]:
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """
            SELECT c.id, c.name, c.username, c.key_prefix, NULL::text AS key_plain, c.enabled, c.expires_at,
                   c.group_id, COALESCE(g.name, '') AS group_name,
                   c.allowed_supervisor_extensions, c.rate_limit_per_minute,
                   c.last_used_at, c.last_used_ip, c.created_at, c.updated_at
            FROM erp_api_clients c
            LEFT JOIN user_groups g ON g.id = c.group_id
            ORDER BY c.id ASC
            """
        )
        now = datetime.now(UTC)
        rows: list[dict[str, Any]] = []
        for row in cursor.fetchall():
            item = dict(row)
            expires_at = item.get("expires_at")
            item["is_expired"] = bool(expires_at and expires_at <= now)
            rows.append(item)
        return rows


def count_erp_clients(connection: psycopg.Connection) -> int:
    with connection.cursor() as cursor:
        cursor.execute("SELECT COUNT(*) FROM erp_api_clients")
        row = cursor.fetchone()
        return int(row[0]) if row else 0


def allowed_extensions_for_erp_client(
    connection: psycopg.Connection,
    client: dict[str, Any],
) -> set[str] | None:
    """Return set of extensions visible to this CRM/ERP client, or None for All Groups."""
    group_id = client.get("group_id")
    if not group_id:
        return None
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT extension FROM user_profiles WHERE group_id = %s",
            (int(group_id),),
        )
        return {str(row[0]).strip() for row in cursor.fetchall() if row[0]}


def create_erp_client(
    connection: psycopg.Connection,
    *,
    name: str,
    username: str,
    expires_at: datetime | None = None,
    group_id: int | None = None,
    allowed_supervisor_extensions: str = "",
    rate_limit_per_minute: int = 120,
) -> tuple[dict[str, Any], str]:
    clean_name = name.strip()
    clean_username = re.sub(r"[^a-zA-Z0-9._-]", "", username.strip().lower())
    if not clean_name:
        raise ValueError("Client name is required.")
    if not clean_username:
        raise ValueError("Valid username is required (letters, numbers, ., _, -).")
    if count_erp_clients(connection) >= MAX_ERP_CLIENTS:
        raise ValueError(f"Maximum limit of {MAX_ERP_CLIENTS} CRM/ERP integrations reached.")

    rate = max(10, min(1200, int(rate_limit_per_minute or 120)))
    allowlist = ",".join(sorted(parse_supervisor_allowlist(allowed_supervisor_extensions)))
    plain_key, key_hash, key_prefix = _generate_api_key()

    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """
            INSERT INTO erp_api_clients (
                name, username, key_hash, key_prefix, key_plain, enabled, expires_at,
                group_id, allowed_supervisor_extensions, rate_limit_per_minute
            )
            VALUES (
                %(name)s, %(username)s, %(key_hash)s, %(key_prefix)s, NULL, TRUE, %(expires_at)s,
                %(group_id)s, %(allowlist)s, %(rate)s
            )
            RETURNING id, name, username, key_prefix, NULL::text AS key_plain, enabled, expires_at,
                      group_id, allowed_supervisor_extensions, rate_limit_per_minute, created_at
            """,
            {
                "name": clean_name,
                "username": clean_username,
                "key_hash": key_hash,
                "key_prefix": key_prefix,
                "expires_at": expires_at,
                "group_id": group_id,
                "allowlist": allowlist,
                "rate": rate,
            },
        )
        client = dict(cursor.fetchone())
    return client, plain_key


def rotate_erp_client_key(
    connection: psycopg.Connection,
    client_id: int,
    *,
    expires_at: datetime | None = None,
    keep_expiry: bool = True,
) -> str | None:
    plain_key, key_hash, key_prefix = _generate_api_key()
    with connection.cursor() as cursor:
        if keep_expiry:
            cursor.execute(
                """
                UPDATE erp_api_clients
                SET key_hash = %s, key_prefix = %s, key_plain = NULL, updated_at = NOW()
                WHERE id = %s
                """,
                (key_hash, key_prefix, client_id),
            )
        else:
            cursor.execute(
                """
                UPDATE erp_api_clients
                SET key_hash = %s, key_prefix = %s, key_plain = NULL, expires_at = %s, updated_at = NOW()
                WHERE id = %s
                """,
                (key_hash, key_prefix, expires_at, client_id),
            )
        return plain_key if cursor.rowcount > 0 else None


def update_erp_client(
    connection: psycopg.Connection,
    client_id: int,
    *,
    name: str,
    enabled: bool,
    expires_at: datetime | None,
    group_id: int | None = None,
    rate_limit_per_minute: int = 120,
) -> bool:
    clean_name = name.strip()
    if not clean_name:
        raise ValueError("Client name is required.")
    rate = max(10, min(1200, int(rate_limit_per_minute or 120)))
    with connection.cursor() as cursor:
        cursor.execute(
            """
            UPDATE erp_api_clients
            SET name = %s,
                enabled = %s,
                expires_at = %s,
                group_id = %s,
                rate_limit_per_minute = %s,
                updated_at = NOW()
            WHERE id = %s
            """,
            (clean_name, enabled, expires_at, group_id, rate, client_id),
        )
        return cursor.rowcount > 0


def delete_erp_client(connection: psycopg.Connection, client_id: int) -> bool:
    with connection.cursor() as cursor:
        cursor.execute("DELETE FROM erp_api_clients WHERE id = %s", (client_id,))
        deleted = cursor.rowcount > 0
    if deleted:
        with _rate_lock:
            _rate_buckets.pop(client_id, None)
            _last_used_cache.pop(client_id, None)
    return deleted


def authenticate_erp_key(
    connection: psycopg.Connection,
    api_key: str | None,
    *,
    username: str | None = None,
    client_ip: str | None = None,
) -> dict[str, Any] | None:
    candidate = str(api_key or "").strip()
    if not candidate:
        return None
    candidate_hash = _hash_key(candidate)
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """
            SELECT c.id, c.name, c.username, c.key_hash, c.key_prefix, c.enabled, c.expires_at,
                   c.group_id, COALESCE(g.name, '') AS group_name,
                   c.allowed_supervisor_extensions, c.rate_limit_per_minute
            FROM erp_api_clients c
            LEFT JOIN user_groups g ON g.id = c.group_id
            WHERE c.key_hash = %s
            LIMIT 1
            """,
            (candidate_hash,),
        )
        row = cursor.fetchone()
    if not row:
        return None
    if not hmac.compare_digest(str(row["key_hash"]), candidate_hash):
        return None
    if not row["enabled"]:
        return None
    expires_at = row.get("expires_at")
    if expires_at and expires_at <= datetime.now(UTC):
        return None
    if username and username.strip():
        if not hmac.compare_digest(str(row["username"]).lower(), username.strip().lower()):
            return None

    client_id = int(row["id"])
    now_mono = time.monotonic()
    last_write = _last_used_cache.get(client_id, 0.0)
    if now_mono - last_write >= _LAST_USED_WRITE_INTERVAL:
        _last_used_cache[client_id] = now_mono
        try:
            with connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE erp_api_clients SET last_used_at = NOW(), last_used_ip = %s WHERE id = %s",
                    (client_ip, client_id),
                )
        except Exception:
            pass

    return dict(row)


def check_rate_limit(client_id: int, limit_per_minute: int) -> bool:
    limit = max(1, int(limit_per_minute or 120))
    now = time.monotonic()
    cutoff = now - 60.0
    with _rate_lock:
        bucket = _rate_buckets[client_id]
        while bucket and bucket[0] < cutoff:
            bucket.popleft()
        if len(bucket) >= limit:
            return False
        bucket.append(now)
        return True


def record_erp_audit(
    connection: psycopg.Connection,
    *,
    client: dict[str, Any] | None,
    action: str,
    target: str = "",
    detail: dict[str, Any] | None = None,
    ip_address: str | None = None,
) -> None:
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO erp_audit_logs (client_id, client_username, action, target, detail, ip_address)
                VALUES (%s, %s, %s, %s, %s::jsonb, %s)
                """,
                (
                    int(client["id"]) if client else None,
                    str(client.get("username") or "") if client else "admin",
                    action[:64],
                    target[:160],
                    json.dumps(detail or {}, default=str),
                    ip_address,
                ),
            )
    except Exception:
        pass


def list_erp_audit_logs(connection: psycopg.Connection, limit: int = 40) -> list[dict[str, Any]]:
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """
            SELECT id, client_username, action, target, detail, ip_address, created_at
            FROM erp_audit_logs
            ORDER BY created_at DESC
            LIMIT %s
            """,
            (max(1, min(200, int(limit))),),
        )
        return [dict(r) for r in cursor.fetchall()]


def get_idempotent_response(
    connection: psycopg.Connection,
    client_id: int,
    idempotency_key: str | None,
) -> tuple[int, dict[str, Any]] | None:
    key = str(idempotency_key or "").strip()[:128]
    if not key:
        return None
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """
            SELECT response_status, response_json
            FROM erp_idempotency_keys
            WHERE client_id = %s AND key = %s
            """,
            (client_id, key),
        )
        row = cursor.fetchone()
    if not row:
        return None
    return int(row["response_status"]), dict(row["response_json"])


def store_idempotent_response(
    connection: psycopg.Connection,
    client_id: int,
    idempotency_key: str | None,
    status_code: int,
    payload: dict[str, Any],
) -> None:
    key = str(idempotency_key or "").strip()[:128]
    if not key:
        return
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO erp_idempotency_keys (client_id, key, response_status, response_json)
                VALUES (%s, %s, %s, %s::jsonb)
                ON CONFLICT (client_id, key) DO NOTHING
                """,
                (client_id, key, status_code, json.dumps(payload, default=str)),
            )
    except Exception:
        pass


def compute_etag(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
    return f'"{hashlib.sha256(raw).hexdigest()[:20]}"'


def encode_cursor(ts_iso: str, item_id: str) -> str:
    raw = json.dumps({"t": ts_iso, "id": item_id}).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_cursor(cursor_token: str | None) -> tuple[str, str] | None:
    token = str(cursor_token or "").strip()
    if not token:
        return None
    try:
        padded = token + "=" * (-len(token) % 4)
        parsed = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
        if isinstance(parsed, dict) and parsed.get("t") and parsed.get("id"):
            return str(parsed["t"]), str(parsed["id"])
    except Exception:
        return None
    return None


def _get_signing_secret(connection: psycopg.Connection) -> str:
    env_secret = os.environ.get("OMNIPBX_ERP_SIGNING_SECRET", "").strip()
    if env_secret:
        return env_secret
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute("SELECT signing_secret FROM erp_sync_state WHERE id = 1")
        row = cursor.fetchone()
    if row and row.get("signing_secret"):
        return str(row["signing_secret"])
    new_secret = secrets.token_urlsafe(48)
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO erp_sync_state (id, signing_secret) VALUES (1, %s) ON CONFLICT (id) DO UPDATE SET signing_secret = EXCLUDED.signing_secret",
            (new_secret,),
        )
    return new_secret


def sign_recording_url_token(
    connection: psycopg.Connection,
    *,
    identifier: str,
    action: str,
    expires_at: int,
) -> str:
    secret = _get_signing_secret(connection)
    msg = f"{identifier}|{action}|{expires_at}".encode("utf-8")
    return hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()


def verify_recording_url_token(
    connection: psycopg.Connection,
    *,
    identifier: str,
    action: str,
    expires_at: int,
    signature: str,
) -> bool:
    if not signature or expires_at <= int(time.time()):
        return False
    expected = sign_recording_url_token(
        connection,
        identifier=identifier,
        action=action,
        expires_at=expires_at,
    )
    return hmac.compare_digest(expected, signature.strip())


def get_active_calls_payload(
    *,
    ext: str = "",
    direction: str = "",
    state: str = "",
) -> dict[str, Any]:
    snapshot = live_event_hub.get_snapshot() or {}
    generated_at_str = str(snapshot.get("generated_at") or "")
    stale = True
    if generated_at_str:
        try:
            gen_dt = datetime.fromisoformat(generated_at_str.replace("Z", "+00:00"))
            stale = (datetime.now(UTC) - gen_dt).total_seconds() > SNAPSHOT_STALE_SECONDS
        except ValueError:
            stale = True

    raw_calls = snapshot.get("active_calls") or []
    ext_filter = ext.strip()
    dir_filter = direction.strip().lower()
    state_filter = state.strip().lower()

    data: list[dict[str, Any]] = []
    inbound = 0
    outbound = 0
    ringing = 0
    answered = 0

    for call in raw_calls:
        call_dir = str(call.get("direction") or "").lower()
        call_state = str(call.get("status") or call.get("state") or "").lower()
        agent_ext = str(call.get("extension") or call.get("agent_extension") or "")
        channel_id = str(call.get("id") or call.get("channel") or "")
        if not agent_ext and channel_id.startswith("PJSIP/"):
            maybe_ext = channel_id.split("/", 1)[1].split("-", 1)[0]
            if re.fullmatch(r"\d{1,8}", maybe_ext):
                agent_ext = maybe_ext

        if ext_filter and agent_ext != ext_filter:
            continue
        if dir_filter and dir_filter != "all" and call_dir != dir_filter:
            continue
        if state_filter and state_filter != "all" and state_filter not in call_state:
            continue

        duration_sec = int(call.get("duration_seconds") or 0)
        started_at = call.get("started_at")
        if not started_at and generated_at_str and duration_sec >= 0:
            try:
                gen_dt = datetime.fromisoformat(generated_at_str.replace("Z", "+00:00"))
                started_at = (gen_dt - timedelta(seconds=duration_sec)).isoformat()
            except ValueError:
                started_at = generated_at_str

        if call_dir == "inbound":
            inbound += 1
        elif call_dir == "outbound":
            outbound += 1
        if "ring" in call_state:
            ringing += 1
        elif call_state in {"up", "answered", "in call", "on call", "connected"}:
            answered += 1

        data.append(
            {
                "channel_id": channel_id,
                "linkedid": str(call.get("linkedid") or ""),
                "agent_ext": agent_ext,
                "agent_name": str(call.get("agent_name") or call.get("display_name") or ""),
                "caller": str(call.get("caller") or call.get("src") or ""),
                "callee": str(call.get("callee") or call.get("dst") or ""),
                "direction": call_dir or "unknown",
                "status": str(call.get("status") or call.get("state") or "unknown"),
                "queue_name": str(call.get("queue_name") or ""),
                "trunk_name": str(call.get("trunk_name") or ""),
                "duration_seconds": duration_sec,
                "started_at": started_at,
                "can_spy": bool(channel_id and "ring" not in call_state),
            }
        )

    return {
        "generated_at": generated_at_str or datetime.now(UTC).isoformat(),
        "stale": stale,
        "summary": {
            "total": len(data),
            "inbound": inbound,
            "outbound": outbound,
            "ringing": ringing,
            "answered": answered,
        },
        "data": data,
    }


def get_extension_status_payload(
    *,
    ext: str = "",
    status_filter: str = "",
) -> dict[str, Any]:
    snapshot = live_event_hub.get_snapshot() or {}
    generated_at_str = str(snapshot.get("generated_at") or "")
    stale = True
    if generated_at_str:
        try:
            gen_dt = datetime.fromisoformat(generated_at_str.replace("Z", "+00:00"))
            stale = (datetime.now(UTC) - gen_dt).total_seconds() > SNAPSHOT_STALE_SECONDS
        except ValueError:
            stale = True

    active_calls_by_ext: dict[str, dict[str, Any]] = {}
    for call in snapshot.get("active_calls") or []:
        channel_id = str(call.get("id") or call.get("channel") or "")
        agent_ext = str(call.get("extension") or call.get("agent_extension") or "")
        if not agent_ext and channel_id.startswith("PJSIP/"):
            maybe_ext = channel_id.split("/", 1)[1].split("-", 1)[0]
            if re.fullmatch(r"\d{1,8}", maybe_ext):
                agent_ext = maybe_ext
        if agent_ext:
            active_calls_by_ext[agent_ext] = call

    ext_filter = ext.strip()
    norm_status_filter = status_filter.strip().lower().replace(" ", "_")

    data: list[dict[str, Any]] = []
    counts = {"total": 0, "online": 0, "on_call": 0, "ringing": 0, "dnd": 0, "offline": 0}

    for user in snapshot.get("active_users") or []:
        u_ext = str(user.get("extension") or "")
        if ext_filter and u_ext != ext_filter:
            continue

        raw_status = str(user.get("status") or "Offline").lower()
        dnd = bool(user.get("dnd") or user.get("dnd_enabled") or raw_status == "dnd")
        active_call = active_calls_by_ext.get(u_ext)

        if active_call:
            c_state = str(active_call.get("status") or "").lower()
            norm_status = "ringing" if "ring" in c_state else "on_call"
        elif dnd:
            norm_status = "dnd"
        elif "ring" in raw_status:
            norm_status = "ringing"
        elif "call" in raw_status or "busy" in raw_status:
            norm_status = "on_call"
        elif "online" in raw_status or "ready" in raw_status or "available" in raw_status:
            norm_status = "online"
        else:
            norm_status = "offline"

        if norm_status_filter and norm_status_filter != "all" and norm_status != norm_status_filter:
            continue

        counts["total"] += 1
        counts[norm_status] = counts.get(norm_status, 0) + 1

        data.append(
            {
                "extension": u_ext,
                "display_name": str(user.get("display_name") or user.get("name") or u_ext),
                "status": norm_status,
                "dnd": dnd,
                "in_call_with": str(active_call.get("caller") or active_call.get("callee") or "") if active_call else None,
                "call_direction": str(active_call.get("direction") or "") if active_call else None,
                "active_linkedid": str(active_call.get("linkedid") or "") if active_call else None,
            }
        )

    return {
        "generated_at": generated_at_str or datetime.now(UTC).isoformat(),
        "stale": stale,
        "summary": counts,
        "data": data,
    }


def classify_missed_reason(rows: list[dict[str, Any]]) -> str:
    """Classify why an inbound call had no human answer based on its CDR legs."""
    dispositions = {str(r.get("disposition") or "").upper() for r in rows}
    lastapps = {str(r.get("lastapp") or "").lower() for r in rows}
    dcontexts = {str(r.get("dcontext") or "").lower() for r in rows}
    has_queue = any(bool(r.get("queue_name")) or "queue" in str(r.get("lastapp") or "").lower() for r in rows)
    has_ivr = any(bool(r.get("ivr_name")) or "ivr" in str(r.get("dcontext") or "").lower() for r in rows)

    if any("after" in ctx or "closed" in ctx or "holiday" in ctx for ctx in dcontexts):
        return "after_hours"
    if "voicemail" in lastapps:
        return "voicemail"
    if has_queue:
        return "queue_abandoned"
    if has_ivr and not any(bool(r.get("callee_extension")) for r in rows):
        return "ivr_abandoned"
    if "BUSY" in dispositions:
        return "busy"
    if "FAILED" in dispositions or "CONGESTION" in dispositions:
        return "failed"
    if not any(bool(r.get("callee_extension")) for r in rows):
        return "dnd_or_offline"
    return "no_answer"


def _is_human_extension_channel(channel: str | None) -> bool:
    ch = str(channel or "").strip()
    return bool(re.match(r"^(?:PJSIP|SIP)/\d{1,8}-", ch, flags=re.IGNORECASE))


def _is_human_answered(rows: list[dict[str, Any]]) -> bool:
    for r in rows:
        if str(r.get("disposition") or "").upper() != "ANSWERED":
            continue
        dstchannel = str(r.get("dstchannel") or "")
        callee_ext = str(r.get("callee_extension") or "")
        if callee_ext and _is_human_extension_channel(dstchannel):
            return True
        if callee_ext and re.fullmatch(r"\d{1,8}", callee_ext) and str(r.get("lastapp") or "") == "Dial":
            return True
    return False


def sync_erp_missed_calls_once(connection: psycopg.Connection, batch_limit: int = 500) -> dict[str, int]:
    """Incrementally scan only newly added CDR rows to maintain zero-missed-call rollup."""
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute("SELECT last_cdr_id FROM erp_sync_state WHERE id = 1")
        state_row = cursor.fetchone()
        last_cdr_id = int(state_row["last_cdr_id"]) if state_row else 0

        cursor.execute(
            f"""
            SELECT id, calldate, linkedid, uniqueid, src, dst, channel, dstchannel,
                   dcontext, lastapp, duration, billsec, disposition, direction,
                   queue_name, ivr_name, caller_extension, callee_extension
            FROM cdr_raw
            WHERE id > %(last_id)s AND {visible_cdr_condition()}
            ORDER BY id ASC
            LIMIT %(limit)s
            """,
            {"last_id": last_cdr_id, "limit": batch_limit},
        )
        new_rows = list(cursor.fetchall())

    if not new_rows:
        return {"scanned": 0, "missed_upserted": 0, "auto_resolved": 0}

    max_id = max(int(r["id"]) for r in new_rows)
    linkedids = sorted({str(r.get("linkedid") or r.get("uniqueid") or "") for r in new_rows if r.get("linkedid") or r.get("uniqueid")})

    # Load all legs for touched linkedids to make accurate whole-call decisions
    by_linkedid: dict[str, list[dict[str, Any]]] = defaultdict(list)
    if linkedids:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT id, calldate, linkedid, uniqueid, src, dst, channel, dstchannel,
                       dcontext, lastapp, duration, billsec, disposition, direction,
                       queue_name, ivr_name, caller_extension, callee_extension
                FROM cdr_raw
                WHERE linkedid = ANY(%s)
                ORDER BY calldate ASC, id ASC
                """,
                (linkedids,),
            )
            for row in cursor.fetchall():
                by_linkedid[str(row["linkedid"])].append(dict(row))

    missed_upserted = 0
    auto_resolved = 0

    for linkedid, legs in by_linkedid.items():
        if not legs:
            continue
        directions = {str(r.get("direction") or "").lower() for r in legs}
        first = legs[0]
        last = legs[-1]
        call_time = last.get("calldate") or first.get("calldate") or datetime.now(UTC)
        if call_time.tzinfo is None:
            call_time = call_time.replace(tzinfo=UTC)

        # Auto-resolve pending/in_progress missed calls when outbound callback is answered
        if "outbound" in directions:
            for r in legs:
                if str(r.get("disposition") or "").upper() == "ANSWERED":
                    target_num = normalize_phone(r.get("dst"))
                    agent_ext = str(r.get("caller_extension") or "")
                    if target_num:
                        with connection.cursor() as cursor:
                            cursor.execute(
                                """
                                UPDATE erp_missed_calls
                                SET status = 'resolved',
                                    resolved_by_ext = COALESCE(NULLIF(%s, ''), resolved_by_ext),
                                    resolved_at = %s,
                                    resolution_source = 'auto_callback',
                                    resolved_call_linkedid = %s,
                                    updated_at = NOW()
                                WHERE normalized_caller = %s
                                  AND status IN ('pending', 'in_progress')
                                  AND last_missed_at <= %s
                                """,
                                (agent_ext, call_time, linkedid, target_num, call_time),
                            )
                            auto_resolved += cursor.rowcount
            continue

        # Only track external inbound calls for Zero-Missed-Call guarantee
        if "inbound" not in directions:
            continue
        if _is_human_answered(legs):
            continue

        caller_raw = str(first.get("src") or "").strip()
        norm_caller = normalize_phone(caller_raw)
        if not norm_caller:
            continue
        queue_or_ext = str(
            next((r.get("callee_extension") for r in reversed(legs) if r.get("callee_extension")), "")
            or next((r.get("queue_name") for r in reversed(legs) if r.get("queue_name")), "")
            or first.get("dst")
            or ""
        )
        reason = classify_missed_reason(legs)
        wait_seconds = max(int(r.get("duration") or 0) for r in legs)

        with connection.cursor(row_factory=dict_row) as cursor:
            # Check if an open missed call already exists for this caller (group repeat callers)
            cursor.execute(
                """
                SELECT linkedid, attempts, first_missed_at
                FROM erp_missed_calls
                WHERE normalized_caller = %s
                  AND status IN ('pending', 'in_progress')
                ORDER BY last_missed_at DESC
                LIMIT 1
                """,
                (norm_caller,),
            )
            existing = cursor.fetchone()
            if existing and existing["linkedid"] != linkedid:
                new_attempts = int(existing["attempts"]) + 1
                priority = "high" if new_attempts >= 3 else "normal"
                cursor.execute(
                    """
                    UPDATE erp_missed_calls
                    SET attempts = %s,
                        last_missed_at = GREATEST(last_missed_at, %s),
                        wait_seconds_last = %s,
                        missed_reason = %s,
                        queue_or_ext = COALESCE(NULLIF(%s, ''), queue_or_ext),
                        priority = %s,
                        updated_at = NOW()
                    WHERE linkedid = %s
                    """,
                    (new_attempts, call_time, wait_seconds, reason, queue_or_ext, priority, existing["linkedid"]),
                )
            else:
                cursor.execute(
                    """
                    INSERT INTO erp_missed_calls (
                        linkedid, caller, normalized_caller, queue_or_ext, missed_reason,
                        attempts, first_missed_at, last_missed_at, wait_seconds_last, priority, status
                    )
                    VALUES (%s, %s, %s, %s, %s, 1, %s, %s, %s, 'normal', 'pending')
                    ON CONFLICT (linkedid) DO UPDATE
                    SET missed_reason = EXCLUDED.missed_reason,
                        wait_seconds_last = EXCLUDED.wait_seconds_last,
                        updated_at = NOW()
                    """,
                    (linkedid, caller_raw, norm_caller, queue_or_ext, reason, call_time, call_time, wait_seconds),
                )
            missed_upserted += 1

    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE erp_sync_state SET last_cdr_id = %s, last_synced_at = NOW() WHERE id = 1",
            (max_id,),
        )
        # Lightweight cleanup of old idempotency keys (> 24h)
        cursor.execute("DELETE FROM erp_idempotency_keys WHERE created_at < NOW() - INTERVAL '24 hours'")

    return {"scanned": len(new_rows), "missed_upserted": missed_upserted, "auto_resolved": auto_resolved}


def resolve_missed_call_record(
    connection: psycopg.Connection,
    linkedid: str,
    *,
    target_status: str,
    resolved_by_ext: str,
    note: str = "",
    source: str = "manual_erp",
    callback_number: str = "",
) -> tuple[int, dict[str, Any]]:
    allowed = {"resolved", "dismissed", "pending"}
    clean_status = target_status.strip().lower()
    if clean_status not in allowed:
        return 400, {"error": {"code": "INVALID_STATUS", "message": "Status must be resolved, dismissed, or pending."}}

    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute("SELECT * FROM erp_missed_calls WHERE linkedid = %s", (linkedid,))
        row = cursor.fetchone()
        if not row:
            return 404, {"error": {"code": "NOT_FOUND", "message": f"Missed call {linkedid} not found."}}

        current_status = str(row["status"])
        if clean_status == current_status:
            return 200, {"status": "ok", "id": linkedid, "call_status": current_status, "idempotent": True}

        if clean_status == "pending":
            cursor.execute(
                """
                UPDATE erp_missed_calls
                SET status = 'pending',
                    claimed_by_ext = NULL,
                    claimed_at = NULL,
                    resolved_by_ext = NULL,
                    resolved_at = NULL,
                    resolution_source = NULL,
                    note = COALESCE(NULLIF(%s, ''), note),
                    updated_at = NOW()
                WHERE linkedid = %s
                RETURNING *
                """,
                (note.strip(), linkedid),
            )
            updated = dict(cursor.fetchone())
            try:
                update_callback_followup(connection, linkedid, completed=False, callback_number=callback_number, note=note)
            except Exception:
                pass
            return 200, {"status": "ok", "data": serialize_missed_call(updated)}

        cursor.execute(
            """
            UPDATE erp_missed_calls
            SET status = %s,
                resolved_by_ext = %s,
                resolved_at = NOW(),
                resolution_source = %s,
                note = COALESCE(NULLIF(%s, ''), note),
                updated_at = NOW()
            WHERE linkedid = %s
            RETURNING *
            """,
            (clean_status, resolved_by_ext.strip(), source, note.strip(), linkedid),
        )
        updated = dict(cursor.fetchone())
        try:
            update_callback_followup(
                connection,
                linkedid,
                completed=(clean_status == "resolved"),
                callback_number=callback_number or str(row["caller"]),
                note=note,
            )
        except Exception:
            pass
        return 200, {"status": "ok", "data": serialize_missed_call(updated)}


def claim_missed_call_record(
    connection: psycopg.Connection,
    linkedid: str,
    *,
    agent_ext: str,
) -> tuple[int, dict[str, Any]]:
    ext = agent_ext.strip()
    if not ext or not re.fullmatch(r"\d{1,8}", ext):
        return 400, {"error": {"code": "INVALID_EXTENSION", "message": "Valid agent_ext is required."}}

    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute("SELECT * FROM erp_missed_calls WHERE linkedid = %s", (linkedid,))
        row = cursor.fetchone()
        if not row:
            return 404, {"error": {"code": "NOT_FOUND", "message": f"Missed call {linkedid} not found."}}
        if row["status"] in {"resolved", "dismissed"}:
            return 409, {
                "error": {
                    "code": "ALREADY_CLOSED",
                    "message": f"Missed call is already {row['status']} by {row.get('resolved_by_ext') or 'system'}.",
                }
            }
        if row["status"] == "in_progress" and row.get("claimed_by_ext") and row["claimed_by_ext"] != ext:
            return 409, {
                "error": {
                    "code": "ALREADY_CLAIMED",
                    "message": f"Missed call is already claimed by extension {row['claimed_by_ext']}.",
                }
            }
        cursor.execute(
            """
            UPDATE erp_missed_calls
            SET status = 'in_progress',
                claimed_by_ext = %s,
                claimed_at = NOW(),
                updated_at = NOW()
            WHERE linkedid = %s
            RETURNING *
            """,
            (ext, linkedid),
        )
        return 200, {"status": "ok", "data": serialize_missed_call(dict(cursor.fetchone()))}


def serialize_missed_call(row: dict[str, Any]) -> dict[str, Any]:
    def _iso(val: Any) -> str | None:
        if isinstance(val, datetime):
            return val.isoformat()
        return str(val) if val else None

    return {
        "id": str(row.get("linkedid") or ""),
        "caller": str(row.get("caller") or ""),
        "normalized_caller": str(row.get("normalized_caller") or ""),
        "queue_or_ext": str(row.get("queue_or_ext") or ""),
        "missed_reason": str(row.get("missed_reason") or "no_answer"),
        "human_answered": False,
        "attempts": int(row.get("attempts") or 1),
        "first_missed_at": _iso(row.get("first_missed_at")),
        "last_missed_at": _iso(row.get("last_missed_at")),
        "wait_seconds_last": int(row.get("wait_seconds_last") or 0),
        "priority": str(row.get("priority") or "normal"),
        "status": str(row.get("status") or "pending"),
        "claimed_by_ext": row.get("claimed_by_ext"),
        "claimed_at": _iso(row.get("claimed_at")),
        "resolved_by_ext": row.get("resolved_by_ext"),
        "resolved_at": _iso(row.get("resolved_at")),
        "resolution_source": row.get("resolution_source"),
        "resolved_call_linkedid": row.get("resolved_call_linkedid"),
        "note": str(row.get("note") or ""),
        "updated_at": _iso(row.get("updated_at")),
    }


def _missed_sync_loop() -> None:
    settings = get_settings()
    while not _worker_stop_event.is_set():
        try:
            with psycopg.connect(settings.db_dsn, autocommit=True) as connection:
                sync_erp_missed_calls_once(connection, batch_limit=500)
        except Exception:
            pass
        _worker_stop_event.wait(15.0)


def start_erp_missed_sync_worker() -> None:
    global _worker_started
    with _worker_lock:
        if _worker_started:
            return
        _worker_stop_event.clear()
        thread = threading.Thread(target=_missed_sync_loop, daemon=True, name="omnipbx-erp-missed-sync")
        thread.start()
        _worker_started = True


def stop_erp_missed_sync_worker() -> None:
    global _worker_started
    with _worker_lock:
        _worker_stop_event.set()
        _worker_started = False
