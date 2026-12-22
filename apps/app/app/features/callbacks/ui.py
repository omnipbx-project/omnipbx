from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
import psycopg

from app.core.db import get_connection
from app.services.call_logs import complete_callback_followup, list_callback_worklist, take_callback_followup, update_callback_followup
from app.services.permissions import allowed_extensions_for_principal
from app.web import render_template


router = APIRouter(tags=["callbacks"])


@router.get("/callbacks", response_class=HTMLResponse)
def callbacks_page(
    request: Request,
    search: str = "",
    open_only: bool = True,
    connection: psycopg.Connection = Depends(get_connection),
) -> HTMLResponse:
    report = list_callback_worklist(connection, search=search, open_only=open_only)
    current_user = getattr(request.state, "current_user", None)
    user_features = set(getattr(request.state, "user_features", set()))
    allowed_exts = allowed_extensions_for_principal(connection, current_user, user_features)
    rows = report["rows"]
    if allowed_exts is not None:
        rows = [
            r for r in rows
            if str(r.get("callee_extension") or "") in allowed_exts
            or str(r.get("caller_extension") or "") in allowed_exts
            or str(r.get("extension") or "") in allowed_exts
        ]
    return render_template(
        request,
        "callbacks/index.html",
        page_title="Follow Up",
        page_description="A simple team list for missed and abandoned calls that still need a callback.",
        active_nav="/callbacks",
        rows=rows,
        summary=report["summary"],
        search=search,
        open_only=open_only,
        page_js=["/static/js/callbacks.js"],
    )


@router.post("/callbacks/{linkedid}/take")
def take_callback_from_ui(
    request: Request,
    linkedid: str,
    connection: psycopg.Connection = Depends(get_connection),
) -> RedirectResponse:
    current_user = getattr(request.state, "current_user", None) or {}
    take_callback_followup(connection, linkedid, actor_username=current_user.get("username") or "Team member")
    return RedirectResponse(url="/callbacks?open_only=1", status_code=303)


@router.post("/callbacks/{linkedid}/done")
def complete_callback_from_ui(
    request: Request,
    linkedid: str,
    connection: psycopg.Connection = Depends(get_connection),
) -> RedirectResponse:
    current_user = getattr(request.state, "current_user", None) or {}
    complete_callback_followup(connection, linkedid, actor_username=current_user.get("username") or "Team member")
    return RedirectResponse(url="/callbacks?open_only=1", status_code=303)


@router.post("/callbacks/{linkedid}/update")
def update_callback_from_ui(
    linkedid: str,
    completed_raw: str | None = Form(default=None),
    callback_number: str = Form(default=""),
    note: str = Form(default=""),
    connection: psycopg.Connection = Depends(get_connection),
) -> RedirectResponse:
    update_callback_followup(
        connection,
        linkedid,
        completed=completed_raw is not None,
        callback_number=callback_number,
        note=note,
    )
    params = urlencode({"search": "", "open_only": "1"})
    return RedirectResponse(url=f"/callbacks?{params}", status_code=303)
