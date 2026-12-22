from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
import psycopg

from app.core.db import get_connection
from app.services.call_records import list_call_records
from app.services.date_ranges import date_range_context, resolve_date_range
from app.services.permissions import allowed_extensions_for_principal
from app.services.setup import get_system_settings
from app.web import render_template


router = APIRouter(tags=["call-records"])


@router.get("/call-records", response_class=HTMLResponse)
def call_records_page(
    request: Request,
    search: str = "",
    direction: str = "all",
    user: str = "all",
    range: str = "7d",
    date_from: str = "",
    date_to: str = "",
    limit: int = 200,
    connection: psycopg.Connection = Depends(get_connection),
) -> HTMLResponse:
    timezone_name = str(get_system_settings(connection).get("timezone") or "UTC")
    resolved_range = resolve_date_range(range, date_from=date_from, date_to=date_to, default="7d", timezone_name=timezone_name)
    report = list_call_records(
        connection,
        search=search,
        direction=direction,
        user=user,
        date_from=resolved_range.date_from or None,
        date_to=resolved_range.date_to or None,
        timezone_name=timezone_name,
        limit=limit,
    )
    current_user = getattr(request.state, "current_user", None)
    user_features = set(getattr(request.state, "user_features", set()))
    allowed_exts = allowed_extensions_for_principal(connection, current_user, user_features)
    rows = report["rows"]
    users = report["users"]
    if allowed_exts is not None:
        rows = [
            r for r in rows
            if str(r.get("caller_extension") or "") in allowed_exts
            or str(r.get("callee_extension") or "") in allowed_exts
            or str(r.get("extension") or "") in allowed_exts
        ]
        users = [u for u in users if str(u.get("extension") or u) in allowed_exts]
    return render_template(
        request,
        "call_records/index.html",
        page_title="Call Records",
        page_description="Recorded calls with simple filters for date, direction, and user.",
        active_nav="/call-records",
        rows=rows,
        summary=report["summary"],
        users=users,
        search=search,
        direction=direction,
        user=user,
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
    )
