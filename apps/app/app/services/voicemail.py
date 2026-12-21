from __future__ import annotations

import re

import psycopg
from psycopg.rows import dict_row


def list_voicemail_mailboxes(connection: psycopg.Connection) -> list[dict]:
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """
            SELECT id, name, mailbox, pin, email, created_at
            FROM voicemail_mailboxes
            ORDER BY mailbox ASC
            """
        )
        return [dict(row) for row in cursor.fetchall()]


def create_voicemail_mailbox(
    connection: psycopg.Connection,
    *,
    name: str,
    mailbox: str,
    pin: str = "",
    email: str = "",
) -> dict:
    clean_name = name.strip()
    clean_mailbox = re.sub(r"\D", "", mailbox.strip())
    clean_pin = re.sub(r"\D", "", pin.strip()) or clean_mailbox
    clean_email = email.strip() or None
    if not clean_name:
        raise ValueError("Mailbox name is required.")
    if not clean_mailbox or len(clean_mailbox) > 12:
        raise ValueError("Enter a valid numeric mailbox number (1-12 digits).")
    if not clean_pin:
        raise ValueError("Enter a numeric PIN.")
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """
            INSERT INTO voicemail_mailboxes (name, mailbox, pin, email)
            VALUES (%s, %s, %s, %s)
            RETURNING id, name, mailbox, pin, email, created_at
            """,
            (clean_name, clean_mailbox, clean_pin, clean_email),
        )
        return dict(cursor.fetchone())


def delete_voicemail_mailbox(connection: psycopg.Connection, mailbox_id: int) -> bool:
    with connection.cursor() as cursor:
        cursor.execute("DELETE FROM voicemail_mailboxes WHERE id = %s", (mailbox_id,))
        return cursor.rowcount > 0
