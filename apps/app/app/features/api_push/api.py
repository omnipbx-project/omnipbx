import asyncio
import json
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import RedirectResponse, StreamingResponse
import psycopg
from starlette import status

from app.core.db import get_connection
from app.core.settings import get_settings
from app.models.api_push import ApiPushSettingsPayload
from app.services.api_push import (
    get_api_push_settings,
    get_test_receiver_urls,
    list_dead_letters,
    list_test_payloads,
    record_test_payload,
    run_push_cycle,
    save_api_push_settings,
)
from app.services.crm_api import is_valid_crm_api_key
from app.services.crm_integrations import get_crm_integration_by_key
from app.services.screen_pop import screen_pop_hub
from app.services.crm_events import crm_event_hub


router = APIRouter(tags=["crm-integration"])


@router.websocket("/ws/crm")
@router.websocket("/crm/ws")
async def crm_events_websocket(websocket: WebSocket) -> None:
    """Stream live normalized call events to an authenticated CRM client."""
    supplied_key = websocket.headers.get("X-API-Key") or websocket.query_params.get("api_key")
    settings = get_settings()
    with psycopg.connect(settings.db_dsn, autocommit=True) as connection:
        integration = get_crm_integration_by_key(connection, supplied_key)
        if not integration:
            await websocket.close(code=4401, reason="Invalid or missing CRM API key")
            return

    await websocket.accept()
    subscriber = crm_event_hub.subscribe(int(integration["id"]))
    try:
        while True:
            try:
                event = await asyncio.wait_for(subscriber.get(), timeout=25)
            except TimeoutError:
                await websocket.send_json({"type": "heartbeat", "source": "omnipbx"})
                continue
            if event.get("_disconnect"):
                await websocket.close(code=4401, reason="CRM connection settings changed")
                return
            await websocket.send_json({"type": "call_event", "source": "omnipbx", "data": event})
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        crm_event_hub.unsubscribe(subscriber)


@router.get("/api-push/settings")
def get_settings_api(
    request: Request,
    connection: psycopg.Connection = Depends(get_connection),
) -> dict[str, object]:
    base_url = str(request.base_url).rstrip("/")
    settings = get_api_push_settings(connection)
    pending = {
        "dead_letters": len(list_dead_letters(connection)),
        "test_payloads": len(list_test_payloads(connection)),
    }
    return {
        "status": "ok",
        "settings": settings,
        "pending": pending,
        "test_webhook": get_test_receiver_urls(base_url),
    }


@router.post("/api-push/settings")
def post_settings_api(
    payload: ApiPushSettingsPayload,
    connection: psycopg.Connection = Depends(get_connection),
) -> dict[str, object]:
    return {"status": "ok", "settings": save_api_push_settings(connection, payload)}


@router.post("/api-push/run")
def run_push_api(
    connection: psycopg.Connection = Depends(get_connection),
) -> dict[str, object]:
    return run_push_cycle(connection)


@router.get("/api-push/dead-letters")
def get_dead_letters_api(
    connection: psycopg.Connection = Depends(get_connection),
) -> dict[str, object]:
    return {"status": "ok", "rows": list_dead_letters(connection)}


@router.get("/api-push/test-payloads")
def get_test_payloads_api(
    request: Request,
    connection: psycopg.Connection = Depends(get_connection),
) -> dict[str, object]:
    base_url = str(request.base_url).rstrip("/")
    return {
        "status": "ok",
        "rows": list_test_payloads(connection),
        "urls": get_test_receiver_urls(base_url),
    }


@router.post("/api-push/test-receiver/{entity_type}")
async def api_push_test_receiver(
    entity_type: str,
    request: Request,
    connection: psycopg.Connection = Depends(get_connection),
) -> dict[str, str]:
    if entity_type not in {"call_logs", "callbacks", "call_events"}:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unknown entity type.")
    payload = await request.json()
    record_test_payload(
        connection,
        entity_type=entity_type,
        source_ip=request.client.host if request.client else None,
        api_key=request.headers.get("X-API-Key"),
        headers_json=dict(request.headers.items()),
        payload_json=payload,
    )
    return {"status": "ok"}


@router.get("/api-push/screen-pop/events")
async def screen_pop_events(
    request: Request,
    extension: str,
    api_key: str = "",
) -> StreamingResponse:
    current_user = getattr(request.state, "current_user", None)
    supplied_key = api_key or request.headers.get("X-API-Key")
    if not current_user:
        settings = get_settings()
        with psycopg.connect(settings.db_dsn, autocommit=True) as connection:
            if not is_valid_crm_api_key(connection, supplied_key):
                raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or missing API key.")

    extension = extension.strip()
    if not extension:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Extension is required.")

    async def event_stream():
        version = screen_pop_hub.version
        last_marker = ""
        latest = screen_pop_hub.latest_for_extension(extension)
        if latest:
            last_marker = _screen_pop_marker(latest)
            yield f"data: {json.dumps(latest, default=str)}\n\n"

        while not await request.is_disconnected():
            next_version = await asyncio.to_thread(screen_pop_hub.wait_for_change, version, 25.0)
            if await request.is_disconnected():
                break
            if next_version == version:
                yield ": keep-alive\n\n"
                continue
            version = next_version
            latest = screen_pop_hub.latest_for_extension(extension)
            if not latest:
                continue
            marker = _screen_pop_marker(latest)
            if marker == last_marker:
                continue
            last_marker = marker
            yield f"data: {json.dumps(latest, default=str)}\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store"},
    )


def _screen_pop_marker(event: dict[str, object]) -> str:
    return "|".join(
        str(event.get(key) or "")
        for key in ("event_id", "linkedid", "uniqueid", "call_status", "published_at")
    )
