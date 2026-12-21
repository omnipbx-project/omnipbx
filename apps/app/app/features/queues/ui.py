from urllib.parse import urlencode

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse
import psycopg
from pydantic import ValidationError
from starlette import status

from app.core.db import get_connection
from app.models.queue import QueueCreate
from app.services.asterisk import sync_asterisk_config
from app.services.audio import save_queue_moh
from app.services.extensions import list_extensions
from app.services.queues import create_queue, delete_queue, list_queues
from app.services.user_management import list_groups
from app.services.voicemail import list_voicemail_mailboxes
from app.web import render_template


router = APIRouter(tags=["queues"])


def _parse_members_csv(value: str) -> list[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


@router.get("/queues", response_class=HTMLResponse)
def queues_page(
    request: Request,
    connection: psycopg.Connection = Depends(get_connection),
) -> HTMLResponse:
    result = request.query_params.get("result", "")
    detail = request.query_params.get("detail", "")
    return render_template(
        request,
        "queues/index.html",
        page_title="Queues",
        page_description="Queues are now isolated into their own feature with separate queue definitions, MOH classes, and dialplan generation.",
        active_nav="/queues",
        result=result,
        detail=detail,
        queues=list_queues(connection),
        extensions=list_extensions(connection),
        groups=list_groups(connection),
        voicemail_mailboxes=list_voicemail_mailboxes(connection),
    )


def _resolve_queue_members(
    connection: psycopg.Connection,
    *,
    member_type: str,
    member_values: list[str],
    members_csv: str,
) -> list[str]:
    clean_type = member_type.strip().lower()
    if clean_type == "group" and member_values:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT DISTINCT ext.extension
                FROM user_profiles profile
                JOIN user_groups group_row ON group_row.id = profile.group_id
                JOIN extensions ext ON ext.extension = profile.extension
                WHERE group_row.name = ANY(%s)
                  AND ext.enabled = TRUE
                ORDER BY ext.extension
                """,
                (member_values,),
            )
            members = [str(row[0]) for row in cursor.fetchall()]
        if not members:
            raise ValueError("Selected group(s) have no enabled extensions assigned.")
        return members
    if member_values:
        return [v.strip() for v in member_values if v.strip()]
    return _parse_members_csv(members_csv)


@router.post("/queues/create")
async def create_queue_from_ui(
    request: Request,
    name: str = Form(...),
    extension: str = Form(...),
    strategy: str = Form(default="ringall"),
    timeout: int = Form(default=20),
    retry: int = Form(default=5),
    wrapuptime: int = Form(default=0),
    max_wait_time_raw: str = Form(default=""),
    member_type: str = Form(default="extension"),
    members_csv: str = Form(default=""),
    voicemail_mailbox: str = Form(default=""),
    announce_position_raw: str | None = Form(default=None),
    enabled_raw: str | None = Form(default=None),
    moh_file: UploadFile | None = File(default=None),
    connection: psycopg.Connection = Depends(get_connection),
) -> RedirectResponse:
    form = await request.form()
    selected_members = [str(v).strip() for v in form.getlist("member_value") if str(v).strip()]
    clean_vm = voicemail_mailbox.strip()
    try:
        moh_file_name = None
        musicclass = "default"
        if moh_file and moh_file.filename:
            moh_file_name, musicclass = save_queue_moh(moh_file, name)
        resolved_members = _resolve_queue_members(
            connection,
            member_type=member_type,
            member_values=selected_members,
            members_csv=members_csv,
        )
        payload = QueueCreate(
            name=name,
            extension=extension,
            strategy=strategy,
            timeout=timeout,
            retry=retry,
            wrapuptime=wrapuptime,
            max_wait_time=int(max_wait_time_raw) if max_wait_time_raw.strip() else None,
            announce_position=announce_position_raw is not None,
            musicclass=musicclass,
            moh_file_name=moh_file_name,
            enabled=enabled_raw is not None,
            voicemail_enabled=bool(clean_vm),
            voicemail_mailbox=clean_vm or None,
            members=resolved_members,
        )
        record = create_queue(connection, payload)
    except (ValidationError, psycopg.errors.UniqueViolation, ValueError) as exc:
        params = urlencode({"result": "error", "detail": str(exc)})
        return RedirectResponse(url=f"/queues?{params}", status_code=status.HTTP_303_SEE_OTHER)

    reload_result = sync_asterisk_config(connection)
    params = urlencode(
        {
            "result": "success",
            "detail": f"Saved queue {record['name']}. Asterisk reload status: {reload_result['status']}.",
        }
    )
    return RedirectResponse(url=f"/queues?{params}", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/queues/{name}/delete")
def delete_queue_from_ui(
    name: str,
    connection: psycopg.Connection = Depends(get_connection),
) -> RedirectResponse:
    try:
        deleted = delete_queue(connection, name)
    except ValueError as exc:
        params = urlencode({"result": "error", "detail": str(exc)})
        return RedirectResponse(url=f"/queues?{params}", status_code=status.HTTP_303_SEE_OTHER)
    if deleted:
        reload_result = sync_asterisk_config(connection)
        params = urlencode(
            {
                "result": "success",
                "detail": f"Deleted queue {name}. Asterisk reload status: {reload_result['status']}.",
            }
        )
    else:
        params = urlencode({"result": "error", "detail": f"Queue {name} was not found."})
    return RedirectResponse(url=f"/queues?{params}", status_code=status.HTTP_303_SEE_OTHER)
