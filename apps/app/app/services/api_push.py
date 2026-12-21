from __future__ import annotations

import hashlib
import html
import json
import re
import socket
import ssl
import threading
import time
from datetime import datetime, timedelta
from urllib import error as urllib_error
from urllib import request as urllib_request

import psycopg
from psycopg.rows import dict_row

from app.core.settings import get_settings
from app.models.api_push import ApiPushSettingsPayload
from app.services.call_logs import list_call_logs, list_callback_worklist
from app.services.screen_pop import screen_pop_hub
from app.services.crm_events import crm_event_hub
from app.services.crm_integrations import list_crm_integrations
from app.services.setup import get_system_settings


HOSTNAME = socket.gethostname()
ENTITY_TYPES = ("call_logs", "callbacks")
_worker_lock = threading.Lock()
_worker_started = False


def get_api_push_settings(connection: psycopg.Connection) -> dict:
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """
            SELECT enabled, call_logs_url, callbacks_url, realtime_events_url, public_base_url, api_key,
                   timeout_seconds, poll_interval_seconds, verify_ssl, batch_limit
            FROM api_push_settings
            WHERE id = 1
            """
        )
        return dict(cursor.fetchone())


def save_api_push_settings(connection: psycopg.Connection, payload: ApiPushSettingsPayload) -> dict:
    values = payload.model_dump()
    with connection.cursor() as cursor:
        cursor.execute(
            """
            UPDATE api_push_settings
            SET
                enabled = %(enabled)s,
                call_logs_url = %(call_logs_url)s,
                callbacks_url = %(callbacks_url)s,
                realtime_events_url = %(realtime_events_url)s,
                public_base_url = %(public_base_url)s,
                api_key = %(api_key)s,
                timeout_seconds = %(timeout_seconds)s,
                poll_interval_seconds = %(poll_interval_seconds)s,
                verify_ssl = %(verify_ssl)s,
                batch_limit = %(batch_limit)s,
                updated_at = NOW()
            WHERE id = 1
            """,
            values,
        )
    return get_api_push_settings(connection)


def list_dead_letters(connection: psycopg.Connection) -> list[dict]:
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """
            SELECT entity_type, entity_key, target_url, retry_count, error_message,
                   TO_CHAR(last_attempt_at, 'YYYY-MM-DD HH24:MI:SS') AS last_attempt_at
            FROM api_push_dead_letters
            WHERE resolved = FALSE
            ORDER BY updated_at DESC
            LIMIT 100
            """
        )
        rows = []
        for row in cursor.fetchall():
            clean = dict(row)
            clean["error_message"] = _summarize_delivery_detail(str(clean.get("error_message") or ""), "error")
            rows.append(clean)
        return rows


def resolve_dead_letters(connection: psycopg.Connection) -> int:
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """
            UPDATE api_push_dead_letters
            SET resolved = TRUE,
                updated_at = NOW()
            WHERE resolved = FALSE
            RETURNING id
            """
        )
        return len(cursor.fetchall())


def list_test_payloads(connection: psycopg.Connection) -> list[dict]:
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """
            SELECT entity_type, source_ip, payload_json::text AS payload_json,
                   TO_CHAR(created_at, 'YYYY-MM-DD HH24:MI:SS') AS created_at
            FROM api_push_test_payloads
            ORDER BY created_at DESC
            LIMIT 100
            """
        )
        return list(cursor.fetchall())


def list_delivery_logs(connection: psycopg.Connection) -> list[dict]:
    timezone_name = _system_timezone(connection)
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """
            SELECT *
            FROM (
                SELECT
                    'delivery' AS source,
                    entity_type,
                    entity_key,
                    event_name,
                    target_url,
                    status,
                    COALESCE(status_detail, '') AS status_detail,
                    payload_json->>'caller' AS caller,
                    payload_json->>'callee' AS callee,
                    payload_json->>'direction' AS direction,
                    payload_json->>'linkedid' AS linkedid,
                    payload_json->>'uniqueid' AS uniqueid,
                    payload_json->>'trunk' AS trunk,
                    COALESCE(payload_json->>'local_timestamp', payload_json->>'timestamp') AS call_time,
                    payload_json->>'duration_seconds' AS duration_seconds,
                    payload_json->>'talk_seconds' AS talk_seconds,
                    payload_json->>'call_result' AS call_result,
                    TO_CHAR(created_at AT TIME ZONE %(timezone)s, 'YYYY-MM-DD HH24:MI:SS') AS created_at,
                    created_at AS sort_at
                FROM api_push_delivery_logs
                UNION ALL
                SELECT
                    'dead_letter' AS source,
                    dead.entity_type,
                    dead.entity_key,
                    dead.payload_json->>'event' AS event_name,
                    dead.target_url,
                    'error' AS status,
                    COALESCE(dead.error_message, '') AS status_detail,
                    dead.payload_json->>'caller' AS caller,
                    dead.payload_json->>'callee' AS callee,
                    dead.payload_json->>'direction' AS direction,
                    dead.payload_json->>'linkedid' AS linkedid,
                    dead.payload_json->>'uniqueid' AS uniqueid,
                    dead.payload_json->>'trunk' AS trunk,
                    COALESCE(dead.payload_json->>'local_timestamp', dead.payload_json->>'timestamp') AS call_time,
                    dead.payload_json->>'duration_seconds' AS duration_seconds,
                    dead.payload_json->>'talk_seconds' AS talk_seconds,
                    dead.payload_json->>'call_result' AS call_result,
                    TO_CHAR(COALESCE(dead.last_attempt_at, dead.created_at) AT TIME ZONE %(timezone)s, 'YYYY-MM-DD HH24:MI:SS') AS created_at,
                    COALESCE(dead.last_attempt_at, dead.created_at) AS sort_at
                FROM api_push_dead_letters dead
                WHERE dead.resolved = FALSE
                  AND NOT EXISTS (
                      SELECT 1
                      FROM api_push_delivery_logs log
                      WHERE log.entity_type = dead.entity_type
                        AND log.entity_key = dead.entity_key
                  )
            ) logs
            ORDER BY sort_at DESC
            LIMIT 10
            """,
            {"timezone": timezone_name},
        )
        return _format_delivery_log_rows(list(cursor.fetchall()), timezone_name)


def record_test_payload(
    connection: psycopg.Connection,
    *,
    entity_type: str,
    source_ip: str | None,
    api_key: str | None,
    headers_json: dict,
    payload_json: dict,
) -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO api_push_test_payloads (entity_type, source_ip, api_key, headers_json, payload_json)
            VALUES (%(entity_type)s, %(source_ip)s, %(api_key)s, %(headers_json)s::jsonb, %(payload_json)s::jsonb)
            """,
            {
                "entity_type": entity_type,
                "source_ip": source_ip,
                "api_key": api_key,
                "headers_json": json.dumps(headers_json),
                "payload_json": json.dumps(payload_json),
            },
        )


def record_delivery_log(
    connection: psycopg.Connection,
    *,
    entity_type: str,
    entity_key: str | None,
    event_name: str | None,
    target_url: str | None,
    status: str,
    status_detail: str | None,
    payload_json: dict[str, object] | None,
) -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO api_push_delivery_logs (
                entity_type, entity_key, event_name, target_url, status, status_detail, payload_json
            )
            VALUES (
                %(entity_type)s, %(entity_key)s, %(event_name)s, %(target_url)s, %(status)s,
                %(status_detail)s, %(payload_json)s::jsonb
            )
            """,
            {
                "entity_type": entity_type,
                "entity_key": entity_key,
                "event_name": event_name,
                "target_url": target_url,
                "status": status,
                "status_detail": status_detail,
                "payload_json": json.dumps(payload_json or {}),
            },
        )


def _format_delivery_log_rows(rows: list[dict], timezone_name: str) -> list[dict]:
    formatted = []
    for row in rows:
        clean = dict(row)
        clean["status_detail"] = _summarize_delivery_detail(str(clean.get("status_detail") or ""), str(clean.get("status") or ""))
        clean["call_time"] = _format_payload_time(str(clean.get("call_time") or ""), timezone_name)
        clean["timezone"] = timezone_name
        formatted.append(clean)
    return formatted


def _system_timezone(connection: psycopg.Connection) -> str:
    try:
        return str(get_system_settings(connection).get("timezone") or "UTC")
    except Exception:
        return "UTC"


def _format_payload_time(value: str, timezone_name: str) -> str:
    if not value:
        return ""
    try:
        from zoneinfo import ZoneInfo

        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            return parsed.strftime("%Y-%m-%d %H:%M:%S")
        return parsed.astimezone(ZoneInfo(timezone_name)).strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return value


def _summarize_delivery_detail(detail: str, status: str) -> str:
    if not detail:
        return "Delivered successfully." if status == "success" else "No response detail returned."

    text = html.unescape(detail).strip()
    http_match = re.search(r"\bHTTP\s+(\d{3})\b", text, flags=re.IGNORECASE)
    http_prefix = f"HTTP {http_match.group(1)}: " if http_match else ""

    if status == "success":
        return f"{http_prefix or 'HTTP 2xx: '}CRM accepted webhook."

    if "Unauthorized" in text:
        return f"{http_prefix or 'HTTP 401: '}Unauthorized - CRM rejected the API key or webhook secret."

    if "api-.pusher.com" in text or "Pusher error" in text:
        return f"{http_prefix or 'HTTP 500: '}CRM Pusher/broadcast config missing or invalid."

    if "SQLSTATE[42S02]" in text or "Base table or view not found" in text:
        table_match = re.search(r"Table '([^']+)' doesn't exist", text)
        table_detail = f" Missing table: {table_match.group(1)}." if table_match else ""
        return f"{http_prefix or 'HTTP 500: '}Laravel database table missing.{table_detail}"

    comment_match = re.search(r"<!--\s*(.*?)\s*-->", text, flags=re.DOTALL)
    if comment_match:
        text = comment_match.group(1)

    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return http_prefix.rstrip(": ") or "No response detail returned."
    return text[:220] + ("..." if len(text) > 220 else "")


def run_push_cycle(connection: psycopg.Connection) -> dict[str, object]:
    integrations = [row for row in list_crm_integrations(connection) if row["enabled"]]
    results: dict[str, object] = {"status": "ok", "connections": {}}
    if not integrations:
        return {"status": "ok", "message": "No CRM connections are enabled.", "connections": {}}

    for integration in integrations:
        connection_id = int(integration["id"])
        prefix = f"crm{connection_id}:"
        connection_results: dict[str, object] = {}
        for entity_type in ENTITY_TYPES:
            target_url = integration[f"{entity_type}_url"]
            if not target_url:
                connection_results[entity_type] = {"status": "skipped", "detail": "No receiver URL configured."}
                continue

            records = _build_records(connection, entity_type, int(integration["batch_limit"]), None)
            pending = _select_pending_records(connection, entity_type, records, key_prefix=prefix)
            if not pending:
                connection_results[entity_type] = {"status": "idle", "count": 0}
                continue

            ok, detail = _push_records(
                target_url=target_url,
                api_key=integration.get("api_key"),
                timeout_seconds=int(integration["timeout_seconds"]),
                verify_ssl=bool(integration["verify_ssl"]),
                entity_type=entity_type,
                records=pending,
            )
            if ok:
                _upsert_push_state(connection, entity_type, pending, status="success")
                connection_results[entity_type] = {"status": "success", "count": len(pending)}
            else:
                retry_count = _next_retry_count(connection, entity_type, pending)
                dead_letter = retry_count >= 5
                _upsert_push_state(connection, entity_type, pending, status="error", error_message=detail, retry_count=retry_count, dead_letter=dead_letter)
                if dead_letter:
                    _record_dead_letters(connection, entity_type, target_url, pending, detail, retry_count)
                connection_results[entity_type] = {
                    "status": "error",
                    "count": len(pending),
                    "detail": detail,
                    "dead_letter": dead_letter,
                }
        results["connections"][integration["name"]] = connection_results

    results["pending"] = {
        "dead_letters": len(list_dead_letters(connection)),
        "test_payloads": len(list_test_payloads(connection)),
    }
    return results


def dispatch_realtime_call_event(event: dict[str, object]) -> None:
    crm_event_hub.publish(event)
    thread = threading.Thread(
        target=_deliver_realtime_call_event,
        args=(event,),
        daemon=True,
        name="omnipbx-realtime-call-webhook",
    )
    thread.start()


def start_api_push_worker() -> None:
    global _worker_started
    with _worker_lock:
        if _worker_started:
            return
        thread = threading.Thread(target=_worker_loop, daemon=True, name="omnipbx-api-push")
        thread.start()
        _worker_started = True


def get_test_receiver_urls(base_url: str) -> dict[str, str]:
    normalized = base_url.rstrip("/")
    return {
        "call_logs_url": f"{normalized}/api-push/test-receiver/call_logs",
        "callbacks_url": f"{normalized}/api-push/test-receiver/callbacks",
        "realtime_events_url": f"{normalized}/api-push/test-receiver/call_events",
    }


def _worker_loop() -> None:
    settings = get_settings()
    while True:
        sleep_seconds = 30
        try:
            with psycopg.connect(settings.db_dsn, autocommit=True) as connection:
                integrations = [row for row in list_crm_integrations(connection) if row["enabled"]]
                if integrations:
                    sleep_seconds = min(int(row.get("poll_interval_seconds") or 30) for row in integrations)
                    run_push_cycle(connection)
        except Exception:
            sleep_seconds = 30
        time.sleep(max(5, min(300, sleep_seconds)))


def _build_records(connection: psycopg.Connection, entity_type: str, limit: int, public_base_url: str | None) -> list[dict]:
    if entity_type == "call_logs":
        return list_call_logs(connection, limit=limit)["rows"]
    return list_callback_worklist(connection, open_only=False, limit=limit)["rows"]


def _build_payload_hash(record: dict) -> str:
    payload = {key: value for key, value in record.items() if key != "recording_url"}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def _deliver_realtime_call_event(event: dict[str, object]) -> None:
    settings = get_settings()
    try:
        with psycopg.connect(settings.db_dsn, autocommit=True) as connection:
            push_settings = get_api_push_settings(connection)
            target_url = push_settings.get("realtime_events_url")
            if not push_settings.get("enabled") or not target_url:
                return

            payload = {
                "source": "omnipbx",
                "hostname": HOSTNAME,
                **event,
            }
            ok, detail, response_json = _post_json(
                target_url=str(target_url),
                api_key=push_settings.get("api_key"),
                timeout_seconds=int(push_settings["timeout_seconds"]),
                verify_ssl=bool(push_settings["verify_ssl"]),
                payload=payload,
            )
            entity_key = str(payload.get("event_id") or payload.get("linkedid") or payload.get("uniqueid") or time.time())
            if ok:
                _publish_screen_pop_from_response(payload, response_json)
            record_delivery_log(
                connection,
                entity_type="call_events",
                entity_key=entity_key,
                event_name=str(payload.get("event") or ""),
                target_url=str(target_url),
                status="success" if ok else "error",
                status_detail=detail,
                payload_json=payload,
            )
            if ok:
                return
            payload_hash = hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode("utf-8")).hexdigest()
            _record_dead_letters(
                connection,
                "call_events",
                str(target_url),
                [{"_entity_key": entity_key, "_payload_hash": payload_hash, **payload}],
                detail,
                retry_count=1,
            )
    except Exception:
        return


def _select_pending_records(
    connection: psycopg.Connection,
    entity_type: str,
    records: list[dict],
    *,
    key_prefix: str = "",
) -> list[dict]:
    state_map = _load_state_map(connection, entity_type)
    pending: list[dict] = []
    now = datetime.now()
    for record in records:
        entity_key = key_prefix + str(record.get("linkedid") or record.get("uniqueid"))
        payload_hash = _build_payload_hash(record)
        state = state_map.get(entity_key)
        if state:
            if state["dead_letter"] and state["payload_hash"] == payload_hash:
                continue
            if state["next_retry_at"] and state["next_retry_at"] > now:
                continue
            if state["payload_hash"] == payload_hash and state["last_status"] == "success":
                continue
        enriched = dict(record)
        enriched["_entity_key"] = entity_key
        enriched["_payload_hash"] = payload_hash
        pending.append(enriched)
    return pending


def _load_state_map(connection: psycopg.Connection, entity_type: str) -> dict[str, dict]:
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """
            SELECT entity_key, payload_hash, last_status, retry_count, dead_letter, next_retry_at
            FROM api_push_state
            WHERE entity_type = %(entity_type)s
            """,
            {"entity_type": entity_type},
        )
        return {row["entity_key"]: dict(row) for row in cursor.fetchall()}


def _push_records(
    *,
    target_url: str,
    api_key: str | None,
    timeout_seconds: int,
    verify_ssl: bool,
    entity_type: str,
    records: list[dict],
) -> tuple[bool, str]:
    payload = {
        "source": "omnipbx",
        "hostname": HOSTNAME,
        "entity": entity_type,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "count": len(records),
        "records": [{k: v for k, v in row.items() if not k.startswith("_")} for row in records],
    }
    ok, detail, _ = _post_json(
        target_url=target_url,
        api_key=api_key,
        timeout_seconds=timeout_seconds,
        verify_ssl=verify_ssl,
        payload=payload,
    )
    return ok, detail


def _post_json(
    *,
    target_url: str,
    api_key: str | None,
    timeout_seconds: int,
    verify_ssl: bool,
    payload: dict[str, object],
) -> tuple[bool, str, dict[str, object] | list[object] | None]:
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["X-API-Key"] = api_key
    request = urllib_request.Request(
        target_url,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    context = None if verify_ssl else ssl._create_unverified_context()
    try:
        with urllib_request.urlopen(request, timeout=timeout_seconds, context=context) as response:
            body = response.read().decode("utf-8", errors="replace")
            return 200 <= response.status < 300, f"HTTP {response.status}: {body or 'OK'}", _parse_json_body(body)
    except urllib_error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        return False, f"HTTP {exc.code}: {body or exc.reason}", _parse_json_body(body)
    except Exception as exc:
        return False, str(exc), None


def _parse_json_body(body: str) -> dict[str, object] | list[object] | None:
    text = str(body or "").strip()
    if not text:
        return None
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return None
    if isinstance(parsed, (dict, list)):
        return parsed
    return None


def _publish_screen_pop_from_response(call_event: dict[str, object], response_json: dict[str, object] | list[object] | None) -> None:
    event_name = str(call_event.get("event") or "")
    if event_name not in {"call.ringing", "call.answered"}:
        return
    extension = str(call_event.get("agent_extension") or "").strip()
    if not extension:
        return
    customer = _extract_customer_payload(response_json)
    if not customer:
        return
    screen_pop_hub.publish(
        extension,
        {
            "call_status": "answered" if event_name == "call.answered" else "ringing",
            "event": event_name,
            "event_id": call_event.get("event_id") or "",
            "caller": call_event.get("caller") or "",
            "callee": call_event.get("callee") or "",
            "direction": call_event.get("direction") or "",
            "linkedid": call_event.get("linkedid") or "",
            "uniqueid": call_event.get("uniqueid") or "",
            "customer": customer,
        },
    )


def _extract_customer_payload(response_json: dict[str, object] | list[object] | None) -> dict[str, object] | None:
    if not isinstance(response_json, dict):
        return None
    candidates = [
        response_json.get("customer"),
        response_json.get("contact"),
        response_json.get("screen_pop"),
    ]
    data = response_json.get("data")
    if isinstance(data, dict):
        candidates.extend([data.get("customer"), data.get("contact"), data.get("screen_pop")])
    for candidate in candidates:
        if isinstance(candidate, dict) and candidate:
            return candidate
    return None


def _upsert_push_state(
    connection: psycopg.Connection,
    entity_type: str,
    records: list[dict],
    *,
    status: str,
    error_message: str | None = None,
    retry_count: int = 0,
    dead_letter: bool = False,
) -> None:
    next_retry_at = None
    last_pushed_at = None
    if status == "error" and not dead_letter:
        next_retry_at = datetime.now() + timedelta(seconds=min(300, max(10, 30 * max(1, retry_count))))
    if status == "success":
        last_pushed_at = datetime.now()
    with connection.cursor() as cursor:
        for record in records:
            cursor.execute(
                """
                INSERT INTO api_push_state (
                    entity_type, entity_key, payload_hash, last_status, retry_count, dead_letter, last_error, next_retry_at, last_pushed_at
                ) VALUES (
                    %(entity_type)s, %(entity_key)s, %(payload_hash)s, %(last_status)s, %(retry_count)s, %(dead_letter)s,
                    %(last_error)s, %(next_retry_at)s, %(last_pushed_at)s
                )
                ON CONFLICT (entity_type, entity_key) DO UPDATE
                SET
                    payload_hash = EXCLUDED.payload_hash,
                    last_status = EXCLUDED.last_status,
                    retry_count = EXCLUDED.retry_count,
                    dead_letter = EXCLUDED.dead_letter,
                    last_error = EXCLUDED.last_error,
                    next_retry_at = EXCLUDED.next_retry_at,
                    last_pushed_at = CASE WHEN EXCLUDED.last_status = 'success' THEN NOW() ELSE api_push_state.last_pushed_at END,
                    updated_at = NOW()
                """,
                {
                    "entity_type": entity_type,
                    "entity_key": record["_entity_key"],
                    "payload_hash": record["_payload_hash"],
                    "last_status": status,
                    "retry_count": retry_count,
                    "dead_letter": dead_letter,
                    "last_error": error_message,
                    "next_retry_at": next_retry_at,
                    "last_pushed_at": last_pushed_at,
                },
            )


def _next_retry_count(connection: psycopg.Connection, entity_type: str, records: list[dict]) -> int:
    if not records:
        return 0
    first = records[0]["_entity_key"]
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """
            SELECT retry_count
            FROM api_push_state
            WHERE entity_type = %(entity_type)s AND entity_key = %(entity_key)s
            """,
            {"entity_type": entity_type, "entity_key": first},
        )
        row = cursor.fetchone()
    return int(row["retry_count"]) + 1 if row else 1


def _record_dead_letters(
    connection: psycopg.Connection,
    entity_type: str,
    target_url: str,
    records: list[dict],
    error_message: str,
    retry_count: int,
) -> None:
    with connection.cursor() as cursor:
        for record in records:
            cursor.execute(
                """
                INSERT INTO api_push_dead_letters (
                    entity_type, entity_key, target_url, payload_hash, payload_json, error_message, retry_count, last_attempt_at, resolved, updated_at
                ) VALUES (
                    %(entity_type)s, %(entity_key)s, %(target_url)s, %(payload_hash)s, %(payload_json)s::jsonb,
                    %(error_message)s, %(retry_count)s, NOW(), FALSE, NOW()
                )
                ON CONFLICT (entity_type, entity_key) DO UPDATE
                SET
                    target_url = EXCLUDED.target_url,
                    payload_hash = EXCLUDED.payload_hash,
                    payload_json = EXCLUDED.payload_json,
                    error_message = EXCLUDED.error_message,
                    retry_count = EXCLUDED.retry_count,
                    last_attempt_at = NOW(),
                    resolved = FALSE,
                    updated_at = NOW()
                """,
                {
                    "entity_type": entity_type,
                    "entity_key": record["_entity_key"],
                    "target_url": target_url,
                    "payload_hash": record["_payload_hash"],
                    "payload_json": json.dumps({k: v for k, v in record.items() if not k.startswith("_")}),
                    "error_message": error_message,
                    "retry_count": retry_count,
                },
            )
