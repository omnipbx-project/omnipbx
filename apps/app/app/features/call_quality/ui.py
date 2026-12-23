from __future__ import annotations

import psycopg
from fastapi import APIRouter, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import HTMLResponse, JSONResponse

from app.core.settings import get_settings
from app.services.call_quality import (
    collect_live_call_quality,
    ensure_call_quality_schema,
    get_call_quality_summary,
    list_call_quality_history,
)
from app.web import render_template


router = APIRouter(tags=["call-quality"])
settings = get_settings()


@router.get("/call-quality", response_class=HTMLResponse)
async def call_quality_page(request: Request) -> HTMLResponse:
    with psycopg.connect(settings.db_dsn, autocommit=True) as conn:
        ensure_call_quality_schema(conn)
        live = collect_live_call_quality(conn)
        summary = get_call_quality_summary(conn)
        history = list_call_quality_history(conn, limit=100)

    return render_template(
        request,
        "call_quality/index.html",
        page_title="Call Quality Monitor",
        page_description="Live and historical RTCP call quality metrics: MOS, jitter, packet loss, and RTT.",
        active_nav="/call-quality",
        page_css=["/static/css/users.css"],
        live_calls=live,
        summary=summary,
        history=history,
    )


@router.get("/api/call-quality/live")
async def call_quality_live_api() -> JSONResponse:
    with psycopg.connect(settings.db_dsn, autocommit=True) as conn:
        ensure_call_quality_schema(conn)
        live = collect_live_call_quality(conn)
        summary = get_call_quality_summary(conn)
    return JSONResponse(jsonable_encoder({"live": live, "summary": summary}))
