from urllib.parse import urlencode
import json
from datetime import UTC, datetime
from uuid import uuid4

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
import psycopg

from app.core.db import get_connection
from app.models.api_push import ApiPushSettingsPayload
from app.services.api_push import (
    list_dead_letters,
    resolve_dead_letters,
    run_push_cycle,
    save_api_push_settings,
)
from app.services.crm_events import crm_event_hub
from app.services.crm_integrations import (
    create_crm_integration,
    delete_crm_integration,
    get_crm_integration,
    list_crm_integrations,
    update_crm_integration,
)
from app.services.softphone import (
    get_softphone_settings,
    ice_servers_from_settings,
    _resolved_webphone_settings,
)
from app.web import render_template


router = APIRouter(tags=["crm-integration"])


@router.get("/crm-integration", response_class=HTMLResponse)
def crm_integration_page(
    request: Request,
    connection: psycopg.Connection = Depends(get_connection),
) -> HTMLResponse:
    integrations = list_crm_integrations(connection)
    base_url = str(request.base_url).rstrip("/")
    softphone_settings = get_softphone_settings(connection)
    forwarded_proto = request.headers.get("x-forwarded-proto", "")
    scheme = forwarded_proto.split(",")[0].strip() if forwarded_proto else request.url.scheme
    webphone_ws_url, sip_domain, public_host = _resolved_webphone_settings(
        softphone_settings,
        request_host=request.headers.get("host", ""),
        request_scheme=scheme,
    )
    ice_servers = ice_servers_from_settings(
        softphone_settings,
        fallback_host=request.headers.get("host", "").split(":")[0],
    )
    ws_scheme = "wss" if scheme == "https" else "ws"
    for integration in integrations:
        integration["websocket_url"] = f"{ws_scheme}://{request.url.netloc}/ws/crm"
        integration["call_logs_api_url"] = f"{base_url}/crm-api/call-logs"
        integration["callbacks_api_url"] = f"{base_url}/crm-api/callbacks"
        integration["config_api_url"] = f"{base_url}/crm-api/extensions/[extension]/webphone-config"
        integration["recordings_api_url"] = f"{base_url}/crm-api/call-recordings/[filename]"
        integration["click_to_call_url"] = f"{base_url}/crm-api/click-to-call"
        integration["live_connections"] = crm_event_hub.subscriber_count(int(integration["id"]))
    result = request.query_params.get("result", "")
    detail = request.query_params.get("detail", "")
    run_output = request.query_params.get("run_output", "")
    return render_template(
        request,
        "api_push/index.html",
        page_title="CRM Integration",
        page_description="Connect OmniPBX to a CRM with live call events and reliable call history delivery.",
        active_nav="/crm-integration",
        integrations=integrations,
        webphone_ws_url=webphone_ws_url,
        sip_domain=sip_domain,
        ice_servers=ice_servers,
        ice_servers_json=json.dumps(ice_servers, indent=2),
        turn_username=softphone_settings.get("turn_username") or "omnipbx",
        turn_credential=softphone_settings.get("turn_credential") or "",
        stun_url=f"stun:{sip_domain}:3478",
        turn_url=f"turn:{sip_domain}:3478",
        base_url=base_url,
        result=result,
        detail=detail,
        run_output=run_output,
        dead_letters=list_dead_letters(connection),
        page_css=["/static/css/crm_integration.css"],
    )


@router.get("/api-push", include_in_schema=False)
def legacy_api_push_page() -> RedirectResponse:
    return RedirectResponse(url="/crm-integration", status_code=308)


@router.post("/crm-integration/connections/create")
def create_crm_connection_from_ui(
    name: str = Form(min_length=1, max_length=120),
    connection: psycopg.Connection = Depends(get_connection),
) -> RedirectResponse:
    created_id = create_crm_integration(connection, name)
    result = "success" if created_id else "error"
    detail = f"Added {name.strip()} to CRM connections." if created_id else "That CRM name is already in use."
    params = urlencode({"result": result, "detail": detail})
    return RedirectResponse(url=f"/crm-integration?{params}", status_code=303)


@router.post("/crm-integration/connections/{integration_id}/save")
def save_crm_connection_from_ui(
    integration_id: int,
    name: str = Form(min_length=1, max_length=120),
    call_logs_url: str = Form(default=""),
    callbacks_url: str = Form(default=""),
    api_key: str = Form(min_length=16, max_length=255),
    enabled_raw: str | None = Form(default=None),
    timeout_seconds: int = Form(default=10, ge=3, le=120),
    poll_interval_seconds: int = Form(default=30, ge=5, le=300),
    batch_limit: int = Form(default=200, ge=1, le=1000),
    verify_ssl_raw: str | None = Form(default=None),
    connection: psycopg.Connection = Depends(get_connection),
) -> RedirectResponse:
    try:
        saved = update_crm_integration(
            connection,
            integration_id,
            name=name,
            enabled=enabled_raw is not None,
            call_logs_url=call_logs_url,
            callbacks_url=callbacks_url,
            api_key=api_key,
            timeout_seconds=timeout_seconds,
            poll_interval_seconds=poll_interval_seconds,
            verify_ssl=verify_ssl_raw is not None,
            batch_limit=batch_limit,
        )
    except psycopg.errors.UniqueViolation:
        saved = False
        detail = "That CRM name or API key is already in use."
    else:
        detail = "CRM connection saved." if saved else "CRM connection was not found."
    if saved:
        crm_event_hub.disconnect(integration_id)
    params = urlencode({"result": "success" if saved else "error", "detail": detail})
    return RedirectResponse(url=f"/crm-integration?{params}", status_code=303)


@router.post("/crm-integration/connections/{integration_id}/delete")
def delete_crm_connection_from_ui(
    integration_id: int,
    connection: psycopg.Connection = Depends(get_connection),
) -> RedirectResponse:
    deleted = delete_crm_integration(connection, integration_id)
    if deleted:
        crm_event_hub.disconnect(integration_id)
    detail = "CRM connection removed." if deleted else "CRM connection was not found."
    params = urlencode({"result": "success" if deleted else "error", "detail": detail})
    return RedirectResponse(url=f"/crm-integration?{params}", status_code=303)


@router.post("/crm-integration/connections/{integration_id}/test-event")
def send_crm_test_event(
    integration_id: int,
    connection: psycopg.Connection = Depends(get_connection),
) -> RedirectResponse:
    integration = get_crm_integration(connection, integration_id)
    count = 0
    if integration and integration["enabled"]:
        count = crm_event_hub.publish(
            {
                "event": "call.test",
                "event_id": f"test|{uuid4()}",
                "direction": "test",
                "caller": "TEST-CALLER",
                "callee": "TEST-EXTENSION",
                "linkedid": f"test-{uuid4()}",
                "timestamp": datetime.now(UTC).isoformat(),
                "test_mode": True,
            },
            connection_id=integration_id,
        )
    if count:
        detail = f"Test event sent to {count} connected CRM client{'s' if count != 1 else ''}."
        result = "success"
    elif not integration or not integration["enabled"]:
        detail = "Enable this CRM connection before sending a test event."
        result = "error"
    else:
        detail = "No CRM client is connected to this WebSocket yet."
        result = "error"
    params = urlencode({"result": result, "detail": detail})
    return RedirectResponse(url=f"/crm-integration?{params}", status_code=303)


@router.post("/api-push/settings/form", include_in_schema=False)
def save_api_push_settings_from_ui(
    enabled_raw: str | None = Form(default=None),
    call_logs_url: str = Form(default=""),
    callbacks_url: str = Form(default=""),
    realtime_events_url: str = Form(default=""),
    public_base_url: str = Form(default=""),
    api_key: str = Form(default=""),
    timeout_seconds: int = Form(default=10),
    poll_interval_seconds: int = Form(default=30),
    batch_limit: int = Form(default=200),
    verify_ssl_raw: str | None = Form(default=None),
    connection: psycopg.Connection = Depends(get_connection),
) -> RedirectResponse:
    payload = ApiPushSettingsPayload(
        enabled=enabled_raw is not None,
        call_logs_url=call_logs_url or None,
        callbacks_url=callbacks_url or None,
        realtime_events_url=realtime_events_url or None,
        public_base_url=public_base_url or None,
        api_key=api_key or None,
        timeout_seconds=timeout_seconds,
        poll_interval_seconds=poll_interval_seconds,
        verify_ssl=verify_ssl_raw is not None,
        batch_limit=batch_limit,
    )
    save_api_push_settings(connection, payload)
    params = urlencode({"result": "success", "detail": "CRM integration settings saved."})
    return RedirectResponse(url=f"/crm-integration?{params}", status_code=303)


@router.post("/crm-integration/run")
@router.post("/api-push/run", include_in_schema=False)
def run_api_push_from_ui(
    connection: psycopg.Connection = Depends(get_connection),
) -> RedirectResponse:
    result = run_push_cycle(connection)
    params = urlencode(
        {
            "result": "success",
            "detail": "Call history delivery cycle finished.",
            "run_output": json.dumps(result, indent=2),
        }
    )
    return RedirectResponse(url=f"/crm-integration?{params}", status_code=303)


@router.post("/crm-integration/dead-letters/resolve")
@router.post("/api-push/dead-letters/resolve", include_in_schema=False)
def resolve_dead_letters_from_ui(
    connection: psycopg.Connection = Depends(get_connection),
) -> RedirectResponse:
    resolved_count = resolve_dead_letters(connection)
    params = urlencode(
        {
            "result": "success",
            "detail": f"Marked {resolved_count} dead letter{'s' if resolved_count != 1 else ''} as resolved.",
        }
    )
    return RedirectResponse(url=f"/crm-integration?{params}", status_code=303)
