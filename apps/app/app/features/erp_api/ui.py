from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
import psycopg

from app.core.db import get_connection
from app.services.setup import get_system_settings
from app.services.erp_integration import (
    MAX_ERP_CLIENTS,
    count_erp_clients,
    create_erp_client,
    delete_erp_client,
    list_erp_audit_logs,
    list_erp_clients,
    record_erp_audit,
    rotate_erp_client_key,
    update_erp_client,
)
from app.services.user_management import list_groups
from app.web import render_template

router = APIRouter(tags=["erp-integration"])


def _parse_expiry(raw: str | None) -> datetime | None:
    text = str(raw or "").strip()
    if not text:
        return None
    if text.isdigit():
        return datetime.now(UTC) + timedelta(days=max(1, int(text)))
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed
    except ValueError:
        return None


def _format_local_time(value: object, tz_name: str) -> str:
    if not value:
        return ""
    try:
        tz = ZoneInfo(tz_name or "UTC")
    except ZoneInfoNotFoundError:
        tz = UTC
    if isinstance(value, datetime):
        dt = value if value.tzinfo else value.replace(tzinfo=UTC)
        return dt.astimezone(tz).strftime("%Y-%m-%d %H:%M:%S")
    return str(value)


def _base_url(request: Request) -> str:
    forwarded_proto = request.headers.get("x-forwarded-proto", "")
    scheme = forwarded_proto.split(",")[0].strip() if forwarded_proto else request.url.scheme
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc
    return f"{scheme}://{host}".rstrip("/")


def _build_erp_openapi(request: Request) -> tuple[dict, list[dict]]:
    full_spec = request.app.openapi()
    erp_paths = {
        path: methods
        for path, methods in (full_spec.get("paths") or {}).items()
        if path.startswith("/api/v1/erp/")
    }
    raw_schemas = ((full_spec.get("components") or {}).get("schemas")) or {}
    needed: set[str] = set()
    queue_text = json.dumps(erp_paths)
    # Collect referenced component schemas transitively.
    import re
    ref_re = re.compile(r"#/components/schemas/([^\"'\\]+)")
    pending = set(ref_re.findall(queue_text))
    while pending:
        name = pending.pop()
        if name in needed or name not in raw_schemas:
            continue
        needed.add(name)
        for dep in ref_re.findall(json.dumps(raw_schemas[name])):
            if dep not in needed:
                pending.add(dep)

    base = _base_url(request)
    filtered_spec = {
        "openapi": full_spec.get("openapi", "3.1.0"),
        "info": {
            "title": "OmniPBX CRM / ERP API",
            "version": (full_spec.get("info") or {}).get("version", "0.1.9"),
            "description": "Live OpenAPI schema generated automatically from the running OmniPBX server. All endpoints require header X-API-Key.",
        },
        "servers": [{"url": base}],
        "paths": erp_paths,
        "components": {
            "securitySchemes": {
                "ApiKeyAuth": {
                    "type": "apiKey",
                    "in": "header",
                    "name": "X-API-Key",
                }
            },
            "schemas": {k: raw_schemas[k] for k in sorted(needed)},
        },
        "security": [{"ApiKeyAuth": []}],
    }

    endpoints: list[dict] = []
    for path in sorted(erp_paths.keys()):
        for method, meta in erp_paths[path].items():
            if method.lower() not in {"get", "post", "put", "patch", "delete"}:
                continue
            params = [
                f"{p.get('name')} ({p.get('in')})"
                for p in (meta.get("parameters") or [])
                if p.get("name") and str(p.get("name")).lower() not in {"x-api-key", "x-api-username", "if-none-match"}
            ]
            endpoints.append({
                "method": method.upper(),
                "path": path,
                "summary": meta.get("summary") or meta.get("description") or "",
                "params": ", ".join(params) or "—",
            })
    return filtered_spec, endpoints


@router.get("/erp-integration/openapi.json")
def erp_openapi_json(request: Request) -> JSONResponse:
    spec, _ = _build_erp_openapi(request)
    return JSONResponse(
        content=spec,
        headers={"Content-Disposition": 'attachment; filename="omnipbx-erp-openapi.json"'},
    )


@router.get("/erp-integration", response_class=HTMLResponse)
def erp_integration_page(
    request: Request,
    connection: psycopg.Connection = Depends(get_connection),
) -> HTMLResponse:
    tz_name = str(get_system_settings(connection).get("timezone") or "UTC")
    clients = list_erp_clients(connection)
    for client in clients:
        client["last_used_display"] = _format_local_time(client.get("last_used_at"), tz_name)
    audit_logs = list_erp_audit_logs(connection, limit=25)
    for log in audit_logs:
        log["created_at_display"] = _format_local_time(log.get("created_at"), tz_name)
    base_url = _base_url(request)
    erp_spec, erp_endpoints = _build_erp_openapi(request)
    return render_template(
        request,
        "erp_api/index.html",
        page_title="CRM / ERP API",
        page_description="Manage up to 10 third-party CRM/ERP API connections with one username and key per client.",
        active_nav="/erp-integration",
        clients=clients,
        client_count=len(clients),
        max_clients=MAX_ERP_CLIENTS,
        groups=list_groups(connection),
        base_url=base_url,
        erp_endpoints=erp_endpoints,
        erp_openapi_json=json.dumps(erp_spec, indent=2),
        audit_logs=audit_logs,
        result=request.query_params.get("result", ""),
        detail=request.query_params.get("detail", ""),
        new_key=request.query_params.get("new_key", ""),
        new_username=request.query_params.get("new_username", ""),
    )


@router.post("/erp-integration/clients/create")
def erp_create_client_ui(
    name: str = Form(min_length=1, max_length=120),
    username: str = Form(min_length=2, max_length=80),
    expires_days: str = Form(default=""),
    group_id_raw: str = Form(default=""),
    rate_limit_per_minute: int = Form(default=120, ge=10, le=1200),
    connection: psycopg.Connection = Depends(get_connection),
) -> RedirectResponse:
    try:
        expires_at = _parse_expiry(expires_days)
        group_id = int(group_id_raw) if group_id_raw.strip().isdigit() else None
        client, plain_key = create_erp_client(
            connection,
            name=name,
            username=username,
            expires_at=expires_at,
            group_id=group_id,
            rate_limit_per_minute=rate_limit_per_minute,
        )
        record_erp_audit(
            connection,
            client=None,
            action="client.create",
            target=client["username"],
            detail={"name": client["name"], "expires_at": str(expires_at) if expires_at else None},
        )
        params = urlencode(
            {
                "result": "success",
                "detail": f"Created '{client['name']}'. You can copy the API key anytime from the client list.",
                "new_key": plain_key,
                "new_username": client["username"],
            }
        )
    except (ValueError, psycopg.errors.UniqueViolation) as exc:
        msg = "That client name or username already exists." if isinstance(exc, psycopg.errors.UniqueViolation) else str(exc)
        params = urlencode({"result": "error", "detail": msg})
    return RedirectResponse(url=f"/erp-integration?{params}", status_code=303)


@router.post("/erp-integration/clients/{client_id}/update")
def erp_update_client_ui(
    client_id: int,
    name: str = Form(min_length=1, max_length=120),
    enabled_raw: str | None = Form(default=None),
    expires_at_raw: str = Form(default=""),
    group_id_raw: str = Form(default=""),
    rate_limit_per_minute: int = Form(default=120, ge=10, le=1200),
    connection: psycopg.Connection = Depends(get_connection),
) -> RedirectResponse:
    try:
        group_id = int(group_id_raw) if group_id_raw.strip().isdigit() else None
        updated = update_erp_client(
            connection,
            client_id,
            name=name,
            enabled=(enabled_raw is not None),
            expires_at=_parse_expiry(expires_at_raw),
            group_id=group_id,
            rate_limit_per_minute=rate_limit_per_minute,
        )
        record_erp_audit(
            connection,
            client=None,
            action="client.update",
            target=str(client_id),
            detail={"name": name, "enabled": enabled_raw is not None},
        )
        params = urlencode(
            {
                "result": "success" if updated else "error",
                "detail": "CRM/ERP client updated." if updated else "Client not found.",
            }
        )
    except (ValueError, psycopg.errors.UniqueViolation) as exc:
        msg = "That client name is already in use." if isinstance(exc, psycopg.errors.UniqueViolation) else str(exc)
        params = urlencode({"result": "error", "detail": msg})
    return RedirectResponse(url=f"/erp-integration?{params}", status_code=303)


@router.post("/erp-integration/clients/{client_id}/rotate")
def erp_rotate_key_ui(
    client_id: int,
    connection: psycopg.Connection = Depends(get_connection),
) -> RedirectResponse:
    plain_key = rotate_erp_client_key(connection, client_id)
    if plain_key:
        record_erp_audit(connection, client=None, action="client.rotate_key", target=str(client_id))
        params = urlencode(
            {
                "result": "success",
                "detail": "API key rotated. Previous key is revoked immediately. Copy the new key now.",
                "new_key": plain_key,
            }
        )
    else:
        params = urlencode({"result": "error", "detail": "Client not found."})
    return RedirectResponse(url=f"/erp-integration?{params}", status_code=303)


@router.post("/erp-integration/clients/{client_id}/delete")
def erp_delete_client_ui(
    client_id: int,
    connection: psycopg.Connection = Depends(get_connection),
) -> RedirectResponse:
    deleted = delete_erp_client(connection, client_id)
    if deleted:
        record_erp_audit(connection, client=None, action="client.delete", target=str(client_id))
    params = urlencode(
        {
            "result": "success" if deleted else "error",
            "detail": "CRM/ERP client and API key deleted." if deleted else "Client not found.",
        }
    )
    return RedirectResponse(url=f"/erp-integration?{params}", status_code=303)
