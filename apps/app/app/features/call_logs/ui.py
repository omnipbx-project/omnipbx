from urllib.parse import urlencode
from io import StringIO
import csv

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
import psycopg

from app.core.db import get_connection
from app.services.call_logs import agent_call_log_scope, list_call_logs, sync_cdr_from_asterisk
from app.services.date_ranges import date_range_context, resolve_date_range
from app.services.permissions import allowed_extensions_for_principal
from app.services.setup import get_system_settings
from app.web import render_template


router = APIRouter(tags=["call-logs"])


def _agent_extension_scope(request: Request) -> str | None:
    return agent_call_log_scope(
        getattr(request.state, "current_user", None),
        set(getattr(request.state, "user_features", set())),
    )


@router.get("/call-logs", response_class=HTMLResponse)
def call_logs_page(
    request: Request,
    search: str = "",
    category: str = "all",
    direction: str = "all",
    range: str = "7d",
    date_from: str | None = None,
    date_to: str | None = None,
    limit: int = 100,
    connection: psycopg.Connection = Depends(get_connection),
) -> HTMLResponse:
    sync_result = sync_cdr_from_asterisk(connection)
    timezone_name = str(get_system_settings(connection).get("timezone") or "UTC")
    resolved_range = resolve_date_range(range, date_from=date_from or "", date_to=date_to or "", default="7d", timezone_name=timezone_name)
    report = list_call_logs(
        connection,
        search=search,
        direction=direction,
        category=category,
        date_from=resolved_range.date_from,
        date_to=resolved_range.date_to,
        timezone_name=timezone_name,
        agent_extension=_agent_extension_scope(request),
        limit=limit,
    )
    current_user = getattr(request.state, "current_user", None)
    user_features = set(getattr(request.state, "user_features", set()))
    allowed_exts = allowed_extensions_for_principal(connection, current_user, user_features)
    rows = report["rows"]
    if allowed_exts is not None:
        rows = [
            r for r in rows
            if str(r.get("caller_extension") or "") in allowed_exts
            or str(r.get("callee_extension") or "") in allowed_exts
            or str(r.get("src") or "") in allowed_exts
            or str(r.get("dst") or "") in allowed_exts
        ]
    return render_template(
        request,
        "call_logs/index.html",
        page_title="Call Log",
        page_description="A simple 3CX-style call log for all, missed, abandoned, incoming, and outgoing calls.",
        active_nav="/call-logs",
        rows=rows,
        summary=report["summary"],
        categories=report["categories"],
        category=report["category"],
        search=search,
        direction=direction,
        range=resolved_range.key,
        date_from=resolved_range.date_from,
        date_to=resolved_range.date_to,
        date_range=date_range_context(
            resolved_range.key,
            date_from=resolved_range.date_from,
            date_to=resolved_range.date_to,
            default="7d",
            timezone_name=timezone_name,
        ),
        limit=limit,
        sync_result=sync_result,
    )


@router.post("/call-logs/sync")
def sync_call_logs_from_ui(
    connection: psycopg.Connection = Depends(get_connection),
) -> RedirectResponse:
    result = sync_cdr_from_asterisk(connection)
    params = urlencode({"search": "", "category": "all", "direction": "all", "range": "7d", "limit": 100})
    params = f"{params}&synced={result['imported']}&updated={result['updated']}"
    return RedirectResponse(url=f"/call-logs?{params}", status_code=303)


@router.get("/call-logs/export")
def export_call_logs(
    request: Request,
    search: str = "",
    category: str = "all",
    direction: str = "all",
    range: str = "7d",
    date_from: str | None = None,
    date_to: str | None = None,
    connection: psycopg.Connection = Depends(get_connection),
) -> Response:
    timezone_name = str(get_system_settings(connection).get("timezone") or "UTC")
    resolved_range = resolve_date_range(range, date_from=date_from or "", date_to=date_to or "", default="7d", timezone_name=timezone_name)
    report = list_call_logs(
        connection,
        search=search,
        direction=direction,
        category=category,
        date_from=resolved_range.date_from,
        date_to=resolved_range.date_to,
        timezone_name=timezone_name,
        agent_extension=_agent_extension_scope(request),
        limit=10000,
    )
    handle = StringIO()
    writer = csv.writer(handle)
    writer.writerow(
        [
            "Time",
            "Type",
            "From",
            "To",
            "Direction",
            "Status",
            "Duration",
            "Talk Time",
            "Route",
            "Trunk",
            "Queue",
            "IVR",
            "Linked ID",
            "Recording",
        ]
    )
    for row in report["rows"]:
        writer.writerow(
            [
                row.get("call_time") or "",
                row.get("call_type") or "",
                row.get("caller") or "",
                row.get("callee") or "",
                row.get("direction") or "",
                row.get("disposition") or "",
                row.get("duration") or 0,
                row.get("billsec") or 0,
                row.get("route_name") or "",
                row.get("trunk_name") or "",
                row.get("queue_name") or "",
                row.get("ivr_name") or "",
                row.get("linkedid") or "",
                row.get("recordingfile") or "",
            ]
        )
    return Response(
        handle.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="omnipbx-call-logs.csv"'},
    )
