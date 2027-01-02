#!/usr/bin/env python3
"""Read-only OmniPBX health smoke check. Exits non-zero if any error is found."""

from __future__ import annotations

import json
import sys

import psycopg

from app.core.settings import get_settings
from app.services.pbx_health import evaluate_pbx_health


def main() -> int:
    settings = get_settings()
    with psycopg.connect(
        host=settings.db_host,
        port=settings.db_port,
        dbname=settings.db_name,
        user=settings.db_user,
        password=settings.db_password,
    ) as connection:
        report = evaluate_pbx_health(connection)
    print(json.dumps(report, indent=2))
    return 0 if report["summary"]["errors"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
