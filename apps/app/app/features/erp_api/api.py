from __future__ import annotations

import re
import time
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field
import psycopg
from psycopg.rows import dict_row
from starlette import status

from app.core.db import get_connection
from app.features.live_overview.service import start_supervisor_action
from app.services.call_logs import resolve_recording_path, visible_cdr_condition
from app.services.permissions import features_for_principal, group_names_by_extension
from app.services.erp_integration import (
    SIGNED_URL_TTL_SECONDS,
    allowed_extensions_for_erp_client,
    authenticate_erp_key,
    check_rate_limit,
    claim_missed_call_record,
    compute_etag,
    decode_cursor,
    encode_cursor,
    get_active_calls_payload,
    get_extension_status_payload,
    get_idempotent_response,
    normalize_phone,
    parse_supervisor_allowlist,
    record_erp_audit,
    resolve_missed_call_record,
    serialize_missed_call,
    sign_recording_url_token,
    store_idempotent_response,
    verify_recording_url_token,
)

router = APIRouter(prefix="/api/v1/erp", tags=["erp-api"])

_SPY_MODE_MAP = {
    "listen": "listen",
    "whisper": "guide",
    "guide": "guide",
    "barge": "join",
    "join": "join",
}


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else ""


def require_erp_client(
    request: Request,
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    x_api_username: str | None = Header(default=None, alias="X-API-Username"),
    connection: psycopg.Connection = Depends(get_connection),
) -> dict[str, Any]:
    client = authenticate_erp_key(
        connection,
        x_api_key,
        username=x_api_username,
        client_ip=_client_ip(request),
    )
    if not client:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": {"code": "INVALID_API_KEY", "message": "Invalid, expired, or missing X-API-Key."}},
            headers={"WWW-Authenticate": "ApiKey"},
        )
    if not check_rate_limit(int(client["id"]), int(client.get("rate_limit_per_minute") or 120)):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={"error": {"code": "RATE_LIMITED", "message": "Rate limit exceeded. Please slow down."}},
        )
    return client


def _json_with_etag(request: Request, payload: dict[str, Any]) -> Response:
    etag = compute_etag(payload)
    if_none_match = request.headers.get("if-none-match", "").strip()
    if if_none_match and if_none_match == etag:
        return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers={"ETag": etag, "Cache-Control": "no-cache"})
    return JSONResponse(content=payload, headers={"ETag": etag, "Cache-Control": "no-cache"})


def _resolve_recording_file(connection: psycopg.Connection, identifier: str) -> tuple[str, Any]:
    clean = identifier.strip()
    if not clean:
        return "", None
    # Try direct filename first
    direct = resolve_recording_path(clean)
    if direct:
        return clean, direct
    # Otherwise look up by linkedid or uniqueid in cdr_raw
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """
            SELECT recordingfile
            FROM cdr_raw
            WHERE (linkedid = %s OR uniqueid = %s)
              AND COALESCE(recordingfile, '') <> ''
            ORDER BY id DESC
            LIMIT 1
            """,
            (clean, clean),
        )
        row = cursor.fetchone()
    if not row or not row.get("recordingfile"):
        return "", None
    filename = str(row["recordingfile"])
    return filename, resolve_recording_path(filename)


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------

@router.get("/health")
def erp_health(client: dict[str, Any] = Depends(require_erp_client)) -> dict[str, Any]:
    return {
        "status": "ok",
        "client": {
            "name": client["name"],
            "username": client["username"],
            "rate_limit_per_minute": int(client.get("rate_limit_per_minute") or 120),
        },
        "server_time": datetime.now(UTC).isoformat(),
    }


# ---------------------------------------------------------------------------
# Feature 3: Active Calls (in-memory cached snapshot, ETag/304)
# ---------------------------------------------------------------------------

@router.get("/calls/active")
def erp_active_calls(
    request: Request,
    ext: str = Query(default=""),
    group: str = Query(default=""),
    direction: str = Query(default="all"),
    state: str = Query(default="all"),
    client: dict[str, Any] = Depends(require_erp_client),
    connection: psycopg.Connection = Depends(get_connection),
) -> Response:
    payload = get_active_calls_payload(ext=ext, direction=direction, state=state)
    allowed_exts = allowed_extensions_for_erp_client(connection, client)
    groups = group_names_by_extension(connection)
    g_filter = group.strip().lower()
    enriched = []
    for item in payload["data"]:
        agent_ext = str(item.get("agent_ext") or "")
        if allowed_exts is not None and agent_ext not in allowed_exts:
            continue
        g_name = groups.get(agent_ext, "")
        if g_filter and g_name.lower() != g_filter:
            continue
        enriched.append({**item, "group_name": g_name})
    payload["data"] = enriched
    payload["summary"]["total"] = len(enriched)
    return _json_with_etag(request, payload)


# ---------------------------------------------------------------------------
# Feature 9: Extension Status (in-memory cached snapshot, ETag/304)
# ---------------------------------------------------------------------------

@router.get("/extensions/status")
def erp_extension_status(
    request: Request,
    ext: str = Query(default=""),
    group: str = Query(default=""),
    status_filter: str = Query(default="all", alias="status"),
    client: dict[str, Any] = Depends(require_erp_client),
    connection: psycopg.Connection = Depends(get_connection),
) -> Response:
    payload = get_extension_status_payload(ext=ext, status_filter=status_filter)
    allowed_exts = allowed_extensions_for_erp_client(connection, client)
    groups = group_names_by_extension(connection)
    g_filter = group.strip().lower()
    enriched = []
    for item in payload["data"]:
        u_ext = str(item.get("extension") or "")
        if allowed_exts is not None and u_ext not in allowed_exts:
            continue
        g_name = groups.get(u_ext, "")
        if g_filter and g_name.lower() != g_filter:
            continue
        enriched.append({**item, "group_name": g_name})
    payload["data"] = enriched
    payload["summary"]["total"] = len(enriched)
    return _json_with_etag(request, payload)


# ---------------------------------------------------------------------------
# Feature 4: Missed / Pending Calls & Resolve (Zero-Missed-Call rollup table)
# ---------------------------------------------------------------------------

@router.get("/calls/missed")
def erp_list_missed_calls(
    request: Request,
    status_filter: str = Query(default="pending", alias="status"),
    ext: str = Query(default=""),
    priority: str = Query(default="all"),
    since: str = Query(default=""),
    updated_since: str = Query(default=""),
    search: str = Query(default=""),
    cursor_token: str = Query(default="", alias="cursor"),
    limit: int = Query(default=50, ge=1, le=200),
    client: dict[str, Any] = Depends(require_erp_client),
    connection: psycopg.Connection = Depends(get_connection),
) -> Response:
    allowed_exts = allowed_extensions_for_erp_client(connection, client)
    where = ["1=1"]
    params: dict[str, Any] = {"limit": limit + 1}

    if allowed_exts is not None:
        where.append("queue_or_ext = ANY(%(allowed_exts)s)")
        params["allowed_exts"] = list(allowed_exts)

    clean_status = status_filter.strip().lower()
    if clean_status and clean_status != "all":
        where.append("status = %(status)s")
        params["status"] = clean_status

    if ext.strip():
        where.append("queue_or_ext = %(ext)s")
        params["ext"] = ext.strip()

    clean_priority = priority.strip().lower()
    if clean_priority in {"normal", "high"}:
        where.append("priority = %(priority)s")
        params["priority"] = clean_priority

    if since.strip():
        where.append("last_missed_at >= %(since)s::timestamptz")
        params["since"] = since.strip()
    elif not updated_since.strip():
        params["since"] = (datetime.now(UTC) - timedelta(hours=24)).isoformat()
        where.append("last_missed_at >= %(since)s::timestamptz")

    if updated_since.strip():
        where.append("updated_at >= %(updated_since)s::timestamptz")
        params["updated_since"] = updated_since.strip()

    if search.strip():
        norm_search = normalize_phone(search) or search.strip()
        where.append("(caller ILIKE %(search)s OR normalized_caller ILIKE %(norm_search)s)")
        params["search"] = f"%{search.strip()}%"
        params["norm_search"] = f"%{norm_search}%"

    decoded = decode_cursor(cursor_token)
    if decoded:
        c_ts, c_id = decoded
        where.append("(last_missed_at, linkedid) < (%(c_ts)s::timestamptz, %(c_id)s)")
        params["c_ts"] = c_ts
        params["c_id"] = c_id

    where_sql = " AND ".join(where)
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            f"""
            SELECT *
            FROM erp_missed_calls
            WHERE {where_sql}
            ORDER BY last_missed_at DESC, linkedid DESC
            LIMIT %(limit)s
            """,
            params,
        )
        rows = list(cursor.fetchall())

        cursor.execute(
            """
            SELECT
                COUNT(*) FILTER (WHERE status = 'pending') AS pending,
                COUNT(*) FILTER (WHERE status = 'in_progress') AS in_progress,
                COUNT(*) FILTER (WHERE status = 'pending' AND priority = 'high') AS high_priority,
                COUNT(*) FILTER (WHERE status = 'resolved' AND resolved_at >= CURRENT_DATE) AS resolved_today
            FROM erp_missed_calls
            """
        )
        summary_row = cursor.fetchone() or {}

    has_more = len(rows) > limit
    page_rows = rows[:limit]
    next_cursor = None
    if has_more and page_rows:
        last_item = page_rows[-1]
        last_ts = last_item["last_missed_at"]
        last_ts_iso = last_ts.isoformat() if isinstance(last_ts, datetime) else str(last_ts)
        next_cursor = encode_cursor(last_ts_iso, str(last_item["linkedid"]))

    groups = group_names_by_extension(connection)
    missed_data = []
    for r in page_rows:
        item = serialize_missed_call(dict(r))
        item["group_name"] = groups.get(str(item.get("queue_or_ext") or ""), "")
        missed_data.append(item)

    payload = {
        "summary": {
            "pending": int(summary_row.get("pending") or 0),
            "in_progress": int(summary_row.get("in_progress") or 0),
            "high_priority": int(summary_row.get("high_priority") or 0),
            "resolved_today": int(summary_row.get("resolved_today") or 0),
        },
        "pagination": {
            "limit": limit,
            "has_more": has_more,
            "next_cursor": next_cursor,
        },
        "data": missed_data,
    }
    return _json_with_etag(request, payload)


@router.get("/calls/missed/{linkedid}")
def erp_get_missed_call(
    linkedid: str,
    _: dict[str, Any] = Depends(require_erp_client),
    connection: psycopg.Connection = Depends(get_connection),
) -> Response:
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute("SELECT * FROM erp_missed_calls WHERE linkedid = %s", (linkedid.strip(),))
        row = cursor.fetchone()
    if not row:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content={"error": {"code": "NOT_FOUND", "message": f"Missed call {linkedid} not found."}},
        )
    return JSONResponse(content={"data": serialize_missed_call(dict(row))})


class ClaimMissedPayload(BaseModel):
    agent_ext: str = Field(min_length=1, max_length=16)


@router.post("/calls/missed/{linkedid}/claim")
def erp_claim_missed_call(
    linkedid: str,
    payload: ClaimMissedPayload,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    client: dict[str, Any] = Depends(require_erp_client),
    connection: psycopg.Connection = Depends(get_connection),
) -> Response:
    cached = get_idempotent_response(connection, int(client["id"]), idempotency_key)
    if cached:
        return JSONResponse(status_code=cached[0], content=cached[1])

    code, body = claim_missed_call_record(connection, linkedid.strip(), agent_ext=payload.agent_ext)
    store_idempotent_response(connection, int(client["id"]), idempotency_key, code, body)
    record_erp_audit(
        connection,
        client=client,
        action="missed.claim",
        target=linkedid.strip(),
        detail={"agent_ext": payload.agent_ext, "status_code": code},
        ip_address=_client_ip(request),
    )
    return JSONResponse(status_code=code, content=body)


class ResolveMissedPayload(BaseModel):
    resolved_by_ext: str = Field(default="", max_length=16)
    status: str = Field(default="resolved", max_length=20)
    callback_number: str = Field(default="", max_length=40)
    note: str = Field(default="", max_length=500)


@router.post("/calls/missed/{linkedid}/resolve")
def erp_resolve_missed_call(
    linkedid: str,
    payload: ResolveMissedPayload,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    client: dict[str, Any] = Depends(require_erp_client),
    connection: psycopg.Connection = Depends(get_connection),
) -> Response:
    cached = get_idempotent_response(connection, int(client["id"]), idempotency_key)
    if cached:
        return JSONResponse(status_code=cached[0], content=cached[1])

    code, body = resolve_missed_call_record(
        connection,
        linkedid.strip(),
        target_status=payload.status,
        resolved_by_ext=payload.resolved_by_ext,
        note=payload.note,
        source="manual_erp",
        callback_number=payload.callback_number,
    )
    store_idempotent_response(connection, int(client["id"]), idempotency_key, code, body)
    record_erp_audit(
        connection,
        client=client,
        action="missed.resolve",
        target=linkedid.strip(),
        detail={"target_status": payload.status, "resolved_by_ext": payload.resolved_by_ext, "status_code": code},
        ip_address=_client_ip(request),
    )
    return JSONResponse(status_code=code, content=body)


class BulkResolvePayload(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=50)
    resolved_by_ext: str = Field(default="", max_length=16)
    status: str = Field(default="resolved", max_length=20)
    note: str = Field(default="", max_length=500)


@router.post("/calls/missed/bulk-resolve")
def erp_bulk_resolve_missed_calls(
    payload: BulkResolvePayload,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    client: dict[str, Any] = Depends(require_erp_client),
    connection: psycopg.Connection = Depends(get_connection),
) -> Response:
    cached = get_idempotent_response(connection, int(client["id"]), idempotency_key)
    if cached:
        return JSONResponse(status_code=cached[0], content=cached[1])

    results: list[dict[str, Any]] = []
    updated_count = 0
    for linkedid in payload.ids[:50]:
        code, body = resolve_missed_call_record(
            connection,
            linkedid.strip(),
            target_status=payload.status,
            resolved_by_ext=payload.resolved_by_ext,
            note=payload.note,
            source="manual_erp",
        )
        ok = 200 <= code < 300
        if ok:
            updated_count += 1
        results.append({"id": linkedid.strip(), "ok": ok, "status_code": code})

    response_body = {"status": "ok", "updated": updated_count, "total": len(results), "results": results}
    store_idempotent_response(connection, int(client["id"]), idempotency_key, 200, response_body)
    record_erp_audit(
        connection,
        client=client,
        action="missed.bulk_resolve",
        target=f"{updated_count}/{len(results)}",
        detail={"target_status": payload.status, "resolved_by_ext": payload.resolved_by_ext},
        ip_address=_client_ip(request),
    )
    return JSONResponse(content=response_body)


# ---------------------------------------------------------------------------
# Feature 5: CDR & Recordings (cursor pagination, ETag, Short-lived Signed URL)
# ---------------------------------------------------------------------------

@router.get("/cdr")
def erp_list_cdr(
    request: Request,
    start_date: str = Query(default=""),
    end_date: str = Query(default=""),
    updated_since: str = Query(default=""),
    ext: str = Query(default=""),
    phone: str = Query(default=""),
    direction: str = Query(default="all"),
    disposition: str = Query(default="all"),
    has_recording: bool | None = Query(default=None),
    cursor_token: str = Query(default="", alias="cursor"),
    limit: int = Query(default=50, ge=1, le=200),
    client: dict[str, Any] = Depends(require_erp_client),
    connection: psycopg.Connection = Depends(get_connection),
) -> Response:
    allowed_exts = allowed_extensions_for_erp_client(connection, client)
    where = [visible_cdr_condition()]
    params: dict[str, Any] = {"limit": limit + 1}

    if allowed_exts is not None:
        where.append("(caller_extension = ANY(%(allowed_exts)s) OR callee_extension = ANY(%(allowed_exts)s))")
        params["allowed_exts"] = list(allowed_exts)

    if start_date.strip():
        where.append("calldate >= %(start_date)s::timestamptz")
        params["start_date"] = start_date.strip()
    elif not updated_since.strip():
        params["start_date"] = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
        where.append("calldate >= %(start_date)s::timestamptz")

    if end_date.strip():
        end_val = end_date.strip()
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", end_val):
            end_val = f"{end_val} 23:59:59+00"
        where.append("calldate <= %(end_date)s::timestamptz")
        params["end_date"] = end_val

    if updated_since.strip():
        where.append("updated_at >= %(updated_since)s::timestamptz")
        params["updated_since"] = updated_since.strip()

    if ext.strip():
        where.append("(caller_extension = %(ext)s OR callee_extension = %(ext)s)")
        params["ext"] = ext.strip()

    if phone.strip():
        norm_p = normalize_phone(phone) or phone.strip()
        where.append("(src ILIKE %(phone)s OR dst ILIKE %(phone)s OR src ILIKE %(norm_phone)s OR dst ILIKE %(norm_phone)s)")
        params["phone"] = f"%{phone.strip()}%"
        params["norm_phone"] = f"%{norm_p}%"

    if direction.strip().lower() != "all":
        where.append("COALESCE(direction, 'unknown') = %(direction)s")
        params["direction"] = direction.strip().lower()

    if disposition.strip().lower() != "all":
        where.append("UPPER(COALESCE(disposition, '')) = %(disposition)s")
        params["disposition"] = disposition.strip().upper()

    if has_recording is True:
        where.append("COALESCE(recordingfile, '') <> '' AND COALESCE(billsec, 0) > 0")
    elif has_recording is False:
        where.append("(COALESCE(recordingfile, '') = '' OR COALESCE(billsec, 0) <= 0)")

    decoded = decode_cursor(cursor_token)
    if decoded:
        c_ts, c_id = decoded
        where.append("(calldate, id) < (%(c_ts)s::timestamptz, %(c_id)s::bigint)")
        params["c_ts"] = c_ts
        params["c_id"] = int(c_id)

    where_sql = " AND ".join(where)
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            f"""
            SELECT id, calldate, uniqueid, linkedid, src, dst, direction,
                   trunk_name, queue_name, caller_extension, callee_extension,
                   disposition, duration, billsec, recordingfile, updated_at
            FROM cdr_raw
            WHERE {where_sql}
            ORDER BY calldate DESC NULLS LAST, id DESC
            LIMIT %(limit)s
            """,
            params,
        )
        rows = list(cursor.fetchall())

    has_more = len(rows) > limit
    page_rows = rows[:limit]
    next_cursor = None
    if has_more and page_rows:
        last_item = page_rows[-1]
        c_dt = last_item["calldate"]
        c_dt_iso = c_dt.isoformat() if isinstance(c_dt, datetime) else str(c_dt)
        next_cursor = encode_cursor(c_dt_iso, str(last_item["id"]))

    base_url = str(request.base_url).rstrip("/")
    groups = group_names_by_extension(connection)
    data: list[dict[str, Any]] = []
    for r in page_rows:
        rec = str(r.get("recordingfile") or "").strip()
        billsec_val = int(r.get("billsec") or 0)
        has_rec = bool(rec and billsec_val > 0)
        rec_id = str(r.get("linkedid") or r.get("uniqueid") or "")
        agent_ext = str(
            r.get("callee_extension")
            if str(r.get("direction") or "") == "inbound"
            else r.get("caller_extension")
            or r.get("callee_extension")
            or ""
        )
        c_dt = r.get("calldate")
        data.append(
            {
                "uniqueid": str(r.get("uniqueid") or ""),
                "linkedid": str(r.get("linkedid") or ""),
                "direction": str(r.get("direction") or "unknown"),
                "caller": str(r.get("src") or ""),
                "callee": str(r.get("dst") or ""),
                "agent_ext": agent_ext,
                "group_name": groups.get(agent_ext, ""),
                "queue_name": str(r.get("queue_name") or ""),
                "trunk_name": str(r.get("trunk_name") or ""),
                "disposition": str(r.get("disposition") or ""),
                "duration": int(r.get("duration") or 0),
                "billsec": billsec_val,
                "call_at": c_dt.isoformat() if isinstance(c_dt, datetime) else str(c_dt or ""),
                "has_recording": has_rec,
                "recording_format": "wav" if has_rec else None,
                "signed_url_endpoint": f"{base_url}/api/v1/erp/recordings/{rec_id}/signed-url" if has_rec else None,
                "recording_url": f"{base_url}/api/v1/erp/recordings/{rec_id}/stream" if has_rec else None,
                "download_url": f"{base_url}/api/v1/erp/recordings/{rec_id}/download" if has_rec else None,
            }
        )

    payload = {
        "pagination": {
            "limit": limit,
            "has_more": has_more,
            "next_cursor": next_cursor,
        },
        "data": data,
    }
    return _json_with_etag(request, payload)


@router.get("/recordings/{identifier}/signed-url")
def erp_recording_signed_url(
    identifier: str,
    request: Request,
    ttl: int = Query(default=SIGNED_URL_TTL_SECONDS, ge=60, le=900),
    client: dict[str, Any] = Depends(require_erp_client),
    connection: psycopg.Connection = Depends(get_connection),
) -> Response:
    clean_id = identifier.strip()
    _, path = _resolve_recording_file(connection, clean_id)
    if not path:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content={"error": {"code": "RECORDING_NOT_FOUND", "message": "Recording file not found."}},
        )
    expires_at = int(time.time()) + ttl
    stream_sig = sign_recording_url_token(connection, identifier=clean_id, action="stream", expires_at=expires_at)
    download_sig = sign_recording_url_token(connection, identifier=clean_id, action="download", expires_at=expires_at)
    base_url = str(request.base_url).rstrip("/")
    record_erp_audit(
        connection,
        client=client,
        action="recording.signed_url",
        target=clean_id,
        detail={"ttl": ttl},
        ip_address=_client_ip(request),
    )
    return JSONResponse(
        content={
            "id": clean_id,
            "format": "wav",
            "expires_in_seconds": ttl,
            "expires_at": expires_at,
            "stream_url": f"{base_url}/api/v1/erp/recordings/{clean_id}/stream?expires={expires_at}&sig={stream_sig}",
            "download_url": f"{base_url}/api/v1/erp/recordings/{clean_id}/download?expires={expires_at}&sig={download_sig}",
        }
    )


def _authorize_recording_access(
    request: Request,
    connection: psycopg.Connection,
    *,
    identifier: str,
    action: str,
    expires: int | None,
    sig: str | None,
    x_api_key: str | None,
) -> None:
    if expires and sig:
        if verify_recording_url_token(
            connection,
            identifier=identifier,
            action=action,
            expires_at=expires,
            signature=sig,
        ):
            return
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": {"code": "INVALID_OR_EXPIRED_SIGNATURE", "message": "Signed URL is invalid or expired."}},
        )
    client = authenticate_erp_key(
        connection,
        x_api_key,
        username=request.headers.get("X-API-Username"),
        client_ip=_client_ip(request),
    )
    if not client:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": {"code": "UNAUTHORIZED", "message": "Valid signed URL or X-API-Key is required."}},
        )


@router.get("/recordings/{identifier}/stream")
def erp_recording_stream(
    identifier: str,
    request: Request,
    expires: int | None = Query(default=None),
    sig: str | None = Query(default=None),
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    connection: psycopg.Connection = Depends(get_connection),
) -> FileResponse:
    clean_id = identifier.strip()
    _authorize_recording_access(
        request,
        connection,
        identifier=clean_id,
        action="stream",
        expires=expires,
        sig=sig,
        x_api_key=x_api_key,
    )
    _, path = _resolve_recording_file(connection, clean_id)
    if not path:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Recording not found.")
    return FileResponse(path, media_type="audio/wav", headers={"Accept-Ranges": "bytes"})


@router.get("/recordings/{identifier}/download")
def erp_recording_download(
    identifier: str,
    request: Request,
    expires: int | None = Query(default=None),
    sig: str | None = Query(default=None),
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    connection: psycopg.Connection = Depends(get_connection),
) -> FileResponse:
    clean_id = identifier.strip()
    _authorize_recording_access(
        request,
        connection,
        identifier=clean_id,
        action="download",
        expires=expires,
        sig=sig,
        x_api_key=x_api_key,
    )
    _, path = _resolve_recording_file(connection, clean_id)
    if not path:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Recording not found.")
    return FileResponse(path, media_type="audio/wav", filename=path.name)


# ---------------------------------------------------------------------------
# Feature 6: ChanSpy (Listen / Whisper / Barge)
# ---------------------------------------------------------------------------

class ChanSpyPayload(BaseModel):
    supervisor_ext: str = Field(min_length=1, max_length=16)
    target_channel: str = Field(default="", max_length=160)
    target_ext: str = Field(default="", max_length=16)
    mode: str = Field(default="listen", max_length=20)


@router.post("/calls/spy")
def erp_chanspy(
    payload: ChanSpyPayload,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    client: dict[str, Any] = Depends(require_erp_client),
    connection: psycopg.Connection = Depends(get_connection),
) -> Response:
    cached = get_idempotent_response(connection, int(client["id"]), idempotency_key)
    if cached:
        return JSONResponse(status_code=cached[0], content=cached[1])

    sup_ext = payload.supervisor_ext.strip()
    if not re.fullmatch(r"\d{1,8}", sup_ext):
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={"error": {"code": "INVALID_SUPERVISOR", "message": "Valid supervisor_ext is required."}},
        )

    # Check PBX group scope & live_overview:supervise permission
    client_allowed_exts = allowed_extensions_for_erp_client(connection, client)
    if client_allowed_exts is not None and sup_ext not in client_allowed_exts:
        return JSONResponse(
            status_code=status.HTTP_403_FORBIDDEN,
            content={
                "error": {
                    "code": "SUPERVISOR_NOT_IN_GROUP",
                    "message": f"Extension {sup_ext} does not belong to this CRM/ERP client's group.",
                }
            },
        )
    sup_features = features_for_principal(connection, {"role": "user", "extension": sup_ext})
    if "live_overview:supervise" not in sup_features:
        return JSONResponse(
            status_code=status.HTTP_403_FORBIDDEN,
            content={
                "error": {
                    "code": "SUPERVISOR_PERMISSION_REQUIRED",
                    "message": f"Extension {sup_ext} does not have Supervisor (ChanSpy) permission in OmniPBX.",
                }
            },
        )

    action = _SPY_MODE_MAP.get(payload.mode.strip().lower())
    if not action:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={"error": {"code": "INVALID_MODE", "message": "Mode must be listen, whisper, or barge."}},
        )

    channel_id = payload.target_channel.strip()
    target_ext = payload.target_ext.strip()
    if not channel_id and target_ext:
        active = get_active_calls_payload(ext=target_ext)
        if not active["data"]:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content={"error": {"code": "CALL_NOT_ACTIVE", "message": f"No active call found for extension {target_ext}."}},
            )
        channel_id = str(active["data"][0]["channel_id"])

    if not channel_id:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={"error": {"code": "TARGET_REQUIRED", "message": "Provide target_channel or target_ext."}},
        )

    if client_allowed_exts is not None:
        ch_ext = target_ext or (channel_id.split("/", 1)[1].split("-", 1)[0] if channel_id.startswith("PJSIP/") else "")
        if ch_ext not in client_allowed_exts:
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content={"error": {"code": "TARGET_NOT_IN_GROUP", "message": "Cannot spy on calls outside this CRM/ERP client's group."}},
            )

    if target_ext and target_ext == sup_ext:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={"error": {"code": "SELF_SPY_NOT_ALLOWED", "message": "Cannot spy on your own extension."}},
        )

    result = start_supervisor_action(
        connection,
        supervisor_extension=sup_ext,
        channel_id=channel_id,
        action=action,
    )
    ok = bool(result.get("ok"))
    code = status.HTTP_200_OK if ok else status.HTTP_409_CONFLICT
    body: dict[str, Any] = (
        {"status": "ok", "mode": payload.mode.strip().lower(), "message": result.get("message")}
        if ok
        else {"error": {"code": "SPY_FAILED", "message": str(result.get("message") or "Unable to start ChanSpy.")}}
    )
    store_idempotent_response(connection, int(client["id"]), idempotency_key, code, body)
    record_erp_audit(
        connection,
        client=client,
        action=f"chanspy.{payload.mode.strip().lower()}",
        target=channel_id,
        detail={"supervisor_ext": sup_ext, "target_ext": target_ext, "ok": ok},
        ip_address=_client_ip(request),
    )
    return JSONResponse(status_code=code, content=body)
