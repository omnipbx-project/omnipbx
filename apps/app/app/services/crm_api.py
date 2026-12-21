from __future__ import annotations

import secrets

from fastapi import Depends, Header, HTTPException, Request
import psycopg
from psycopg.rows import dict_row
from starlette import status

from app.core.db import get_connection


def get_crm_api_key(connection: psycopg.Connection) -> str:
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute("SELECT api_key FROM api_push_settings WHERE id = 1")
        row = cursor.fetchone()
    return str(row.get("api_key") or "").strip() if row else ""


def is_valid_crm_api_key(connection: psycopg.Connection, supplied_key: str | None) -> bool:
    candidate = str(supplied_key or "").strip()
    if not candidate:
        return False
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            "SELECT api_key FROM crm_integrations WHERE enabled = TRUE AND api_key = %(api_key)s LIMIT 1",
            {"api_key": candidate},
        )
        row = cursor.fetchone()
        if row and secrets.compare_digest(str(row["api_key"]), candidate):
            return True
        cursor.execute(
            "SELECT migration_key FROM crm_integration_migrations WHERE migration_key = 'api_push_to_crm_integrations_v1'"
        )
        migrated = cursor.fetchone()
        if migrated and migrated.get("migration_key") == "api_push_to_crm_integrations_v1":
            return False
    configured_key = get_crm_api_key(connection)
    return bool(configured_key and secrets.compare_digest(configured_key, candidate))


def require_crm_api_key(
    request: Request,
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    connection: psycopg.Connection = Depends(get_connection),
) -> None:
    candidate = x_api_key or request.query_params.get("api_key")
    if not is_valid_crm_api_key(connection, candidate):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing CRM API key.",
            headers={"WWW-Authenticate": "ApiKey"},
        )
