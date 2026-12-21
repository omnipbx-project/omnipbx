from __future__ import annotations

import secrets

import psycopg
from psycopg.rows import dict_row


def list_crm_integrations(connection: psycopg.Connection) -> list[dict]:
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """
            SELECT id, name, enabled, call_logs_url, callbacks_url, api_key,
                   timeout_seconds, poll_interval_seconds, verify_ssl, batch_limit,
                   TO_CHAR(created_at, 'YYYY-MM-DD HH24:MI:SS') AS created_at
            FROM crm_integrations
            ORDER BY id
            """
        )
        return [dict(row) for row in cursor.fetchall()]


def get_crm_integration_by_key(connection: psycopg.Connection, api_key: str | None) -> dict | None:
    candidate = str(api_key or "").strip()
    if not candidate:
        return None
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """
            SELECT id, name, enabled
            FROM crm_integrations
            WHERE api_key = %(api_key)s AND enabled = TRUE
            LIMIT 1
            """,
            {"api_key": candidate},
        )
        row = cursor.fetchone()
        return dict(row) if row else None


def get_crm_integration(connection: psycopg.Connection, integration_id: int) -> dict | None:
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            "SELECT id, name, enabled FROM crm_integrations WHERE id = %s",
            (integration_id,),
        )
        row = cursor.fetchone()
        return dict(row) if row else None


def create_crm_integration(connection: psycopg.Connection, name: str) -> int | None:
    key = secrets.token_urlsafe(32)
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """
            INSERT INTO crm_integrations (name, api_key)
            VALUES (%(name)s, %(api_key)s)
            ON CONFLICT (name) DO NOTHING
            RETURNING id
            """,
            {"name": name.strip(), "api_key": key},
        )
        row = cursor.fetchone()
        return int(row["id"]) if row else None


def update_crm_integration(
    connection: psycopg.Connection,
    integration_id: int,
    *,
    name: str,
    enabled: bool,
    call_logs_url: str | None,
    callbacks_url: str | None,
    api_key: str,
    timeout_seconds: int,
    poll_interval_seconds: int,
    verify_ssl: bool,
    batch_limit: int,
) -> bool:
    with connection.cursor() as cursor:
        cursor.execute("SELECT name FROM crm_integrations WHERE id = %s", (integration_id,))
        previous = cursor.fetchone()
        if not previous:
            return False
        cursor.execute(
            """
            UPDATE crm_integrations
            SET name = %(name)s,
                enabled = %(enabled)s,
                call_logs_url = %(call_logs_url)s,
                callbacks_url = %(callbacks_url)s,
                api_key = %(api_key)s,
                timeout_seconds = %(timeout_seconds)s,
                poll_interval_seconds = %(poll_interval_seconds)s,
                verify_ssl = %(verify_ssl)s,
                batch_limit = %(batch_limit)s,
                updated_at = NOW()
            WHERE id = %(id)s
            """,
            {
                "id": integration_id,
                "name": name.strip(),
                "enabled": enabled,
                "call_logs_url": call_logs_url or None,
                "callbacks_url": callbacks_url or None,
                "api_key": api_key.strip(),
                "timeout_seconds": timeout_seconds,
                "poll_interval_seconds": poll_interval_seconds,
                "verify_ssl": verify_ssl,
                "batch_limit": batch_limit,
            },
        )
        updated = cursor.rowcount > 0
        if updated and previous[0] == "Default CRM":
            cursor.execute(
                "UPDATE api_push_settings SET api_key = %s, updated_at = NOW() WHERE id = 1",
                (api_key.strip(),),
            )
        return updated


def delete_crm_integration(connection: psycopg.Connection, integration_id: int) -> bool:
    with connection.cursor() as cursor:
        cursor.execute("DELETE FROM crm_integrations WHERE id = %s", (integration_id,))
        return cursor.rowcount > 0
