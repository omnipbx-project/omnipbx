from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import threading
import time
from urllib import request as urllib_request

import psycopg
from psycopg.rows import dict_row

from app.core.settings import get_settings
from app.services.call_routing import find_outbound_health_warnings, list_call_routing_item_rules
from app.services.trunks import list_trunks
from app.services.user_management import profiles_by_extension


logger = logging.getLogger(__name__)

_stop_event = threading.Event()
_worker_lock = threading.Lock()
_worker_started = False
_last_alert_sent: dict[str, float] = {}
ALERT_COOLDOWN_SECONDS = 900.0  # 15 minutes per unique issue key
CHECK_INTERVAL_SECONDS = 180.0  # 3 minutes


def fetch_trunk_registration_statuses() -> dict[str, str]:
    """Parse `asterisk -rx 'pjsip show registrations'` into {trunk_name: status}."""
    try:
        completed = subprocess.run(
            ["asterisk", "-rx", "pjsip show registrations"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return {}
    if completed.returncode != 0:
        return {}
    statuses: dict[str, str] = {}
    for line in completed.stdout.splitlines():
        match = re.match(r"^\s*reg-([^\s/]+)/\S+\s+\S+\s+(\S+)", line)
        if match:
            statuses[match.group(1)] = match.group(2)
    return statuses


def _fetch_inbound_and_queue_issues(connection: psycopg.Connection, trunks: list[dict]) -> tuple[list[str], list[str]]:
    inbound_issues: list[str] = []
    queue_issues: list[str] = []
    enabled_trunks = {str(t["name"]) for t in trunks if t.get("enabled")}

    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute("SELECT extension FROM extensions WHERE enabled = TRUE")
        enabled_exts = {str(r["extension"]) for r in cursor.fetchall()}

        cursor.execute("SELECT id, name, extension, enabled FROM queues_custom")
        queues = list(cursor.fetchall())
        enabled_queues = {str(q["extension"]) for q in queues if q.get("enabled")}

        cursor.execute("SELECT id, name, extension, enabled FROM ring_groups")
        ring_groups = list(cursor.fetchall())
        enabled_ring_groups = {str(rg["extension"]) for rg in ring_groups if rg.get("enabled")}

        cursor.execute("SELECT extension FROM ivr_menus WHERE enabled = TRUE")
        enabled_ivrs = {str(r["extension"]) for r in cursor.fetchall()}

        cursor.execute("SELECT name, trunk_name, destination_type, destination_value FROM inbound_routes WHERE enabled = TRUE")
        inbound_routes = list(cursor.fetchall())

        cursor.execute("SELECT queue_id, COUNT(*) AS cnt FROM queue_members_custom GROUP BY queue_id")
        queue_member_counts = {int(r["queue_id"]): int(r["cnt"]) for r in cursor.fetchall()}

        cursor.execute("SELECT ring_group_id, COUNT(*) AS cnt FROM ring_group_members GROUP BY ring_group_id")
        rg_member_counts = {int(r["ring_group_id"]): int(r["cnt"]) for r in cursor.fetchall()}

    for route in inbound_routes:
        rname = str(route["name"])
        tname = str(route.get("trunk_name") or "").strip()
        if tname and tname not in enabled_trunks:
            inbound_issues.append(f"Inbound Route '{rname}' points to missing or disabled trunk '{tname}'.")
        dtype = str(route.get("destination_type") or "").strip()
        dvals = [p.strip() for p in str(route.get("destination_value") or "").split(",") if p.strip()]
        if dtype == "extension":
            for ext in dvals:
                if ext not in enabled_exts:
                    inbound_issues.append(f"Inbound Route '{rname}' points to missing or disabled extension '{ext}'.")
        elif dtype == "queue":
            for qext in dvals:
                if qext not in enabled_queues:
                    inbound_issues.append(f"Inbound Route '{rname}' points to missing or disabled queue '{qext}'.")
        elif dtype == "ring_group":
            for rgext in dvals:
                if rgext not in enabled_ring_groups:
                    inbound_issues.append(f"Inbound Route '{rname}' points to missing or disabled ring group '{rgext}'.")
        elif dtype == "ivr":
            for ivrext in dvals:
                if ivrext not in enabled_ivrs:
                    inbound_issues.append(f"Inbound Route '{rname}' points to missing or disabled IVR '{ivrext}'.")

    for queue in queues:
        if queue.get("enabled") and queue_member_counts.get(int(queue["id"]), 0) == 0:
            queue_issues.append(f"Enabled queue '{queue['name']}' ({queue['extension']}) has no members.")

    for rg in ring_groups:
        if rg.get("enabled") and rg_member_counts.get(int(rg["id"]), 0) == 0:
            queue_issues.append(f"Enabled ring group '{rg['name']}' ({rg['extension']}) has no members.")

    return inbound_issues, queue_issues


def _count_recent_outbound_zero_sec_fails(connection: psycopg.Connection, window_minutes: int = 10) -> int:
    try:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT COUNT(*) AS cnt
                FROM cdr_raw
                WHERE direction = 'outbound'
                  AND duration = 0
                  AND COALESCE(trunk_name, '') = ''
                  AND calldate >= NOW() - (%s || ' minutes')::interval
                """,
                (str(int(window_minutes)),),
            )
            row = cursor.fetchone()
            return int(row["cnt"]) if row else 0
    except Exception:
        return 0


def evaluate_pbx_health(
    connection: psycopg.Connection,
    *,
    trunk_registrations: dict[str, str] | None = None,
    zero_sec_threshold: int = 3,
    window_minutes: int = 10,
) -> dict[str, object]:
    """Run a unified PBX health check across trunks, routes, queues, and recent failed outbound calls."""
    trunks = list_trunks(connection)
    rules = list_call_routing_item_rules(connection, "outgoing-calls", "routes")
    profiles = profiles_by_extension(connection)
    reg_statuses = fetch_trunk_registration_statuses() if trunk_registrations is None else trunk_registrations

    enabled_reg_trunks = [t for t in trunks if t.get("enabled") and t.get("register_enabled")]
    trunk_issues: list[str] = []
    registered_count = 0
    for trunk in enabled_reg_trunks:
        tname = str(trunk["name"])
        st = reg_statuses.get(tname, "Unknown")
        if st == "Registered":
            registered_count += 1
        else:
            trunk_issues.append(f"Trunk '{tname}' registration status is '{st}'.")

    outbound_issues = find_outbound_health_warnings(rules, trunks, profiles)
    inbound_issues, queue_issues = _fetch_inbound_and_queue_issues(connection, trunks)
    zero_sec_fails = _count_recent_outbound_zero_sec_fails(connection, window_minutes=window_minutes)
    fail_spike_issues: list[str] = []
    if zero_sec_fails >= zero_sec_threshold:
        fail_spike_issues.append(
            f"{zero_sec_fails} outbound calls failed in 0s without reaching a trunk in the last {window_minutes} minutes."
        )

    checks = [
        {
            "key": "trunks",
            "label": "SIP Trunks",
            "status": "error" if trunk_issues else "ok",
            "detail": (
                "; ".join(trunk_issues)
                if trunk_issues
                else f"{registered_count}/{len(enabled_reg_trunks)} registered trunk(s) online."
            ),
        },
        {
            "key": "outbound_routes",
            "label": "Outbound Routes",
            "status": "error" if outbound_issues else "ok",
            "detail": " ".join(outbound_issues) if outbound_issues else "No conflicts or missing trunks.",
        },
        {
            "key": "inbound_routes",
            "label": "Inbound Routes",
            "status": "error" if inbound_issues else "ok",
            "detail": " ".join(inbound_issues) if inbound_issues else "All inbound destinations are active.",
        },
        {
            "key": "queues",
            "label": "Queues & Ring Groups",
            "status": "warning" if queue_issues else "ok",
            "detail": " ".join(queue_issues) if queue_issues else "All enabled queues and ring groups have members.",
        },
        {
            "key": "outbound_failures",
            "label": f"0s Outbound Fails ({window_minutes}m)",
            "status": "warning" if fail_spike_issues else "ok",
            "detail": fail_spike_issues[0] if fail_spike_issues else f"{zero_sec_fails} failed in last {window_minutes}m.",
        },
    ]
    error_count = sum(1 for c in checks if c["status"] == "error")
    warning_count = sum(1 for c in checks if c["status"] == "warning")
    issues = [*trunk_issues, *outbound_issues, *inbound_issues, *queue_issues, *fail_spike_issues]

    return {
        "ok": error_count == 0 and warning_count == 0,
        "summary": {
            "errors": error_count,
            "warnings": warning_count,
            "trunks_total": len(enabled_reg_trunks),
            "trunks_registered": registered_count,
            "zero_sec_fails": zero_sec_fails,
        },
        "checks": checks,
        "issues": issues,
    }


def _send_health_webhook(alert_type: str, message: str, meta: dict[str, object]) -> bool:
    url = os.environ.get("OMNIPBX_ALERT_WEBHOOK_URL", "").strip()
    if not url:
        return False
    payload = json.dumps({"source": "omnipbx", "type": alert_type, "message": message, "meta": meta}).encode("utf-8")
    req = urllib_request.Request(url, data=payload, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib_request.urlopen(req, timeout=8) as resp:
            return 200 <= resp.status < 300
    except Exception:
        return False


def run_health_alerts_once(connection: psycopg.Connection) -> dict[str, object]:
    report = evaluate_pbx_health(connection)
    sent: list[str] = []
    now = time.monotonic()
    for check in report["checks"]:
        if check["status"] == "ok":
            _last_alert_sent.pop(check["key"], None)
            continue
        key = str(check["key"])
        if now - _last_alert_sent.get(key, 0.0) < ALERT_COOLDOWN_SECONDS:
            continue
        if _send_health_webhook(
            f"pbx_health.{key}",
            f"[OmniPBX {check['status'].upper()}] {check['label']}: {check['detail']}",
            {"check": check, "summary": report["summary"]},
        ):
            _last_alert_sent[key] = now
            sent.append(key)
    return {"ok": report["ok"], "summary": report["summary"], "alerts_sent": sent}


def _health_loop() -> None:
    settings = get_settings()
    if _stop_event.wait(30.0):
        return
    while not _stop_event.is_set():
        try:
            with psycopg.connect(settings.db_dsn, autocommit=True) as connection:
                result = run_health_alerts_once(connection)
                if not result["ok"]:
                    logger.warning("PBX health issues detected: %s", result)
        except Exception:
            logger.exception("PBX health check loop error")
        _stop_event.wait(CHECK_INTERVAL_SECONDS)


def start_health_alert_worker() -> None:
    global _worker_started
    with _worker_lock:
        if _worker_started:
            return
        _stop_event.clear()
        thread = threading.Thread(target=_health_loop, name="omnipbx-health-monitor", daemon=True)
        thread.start()
        _worker_started = True


def stop_health_alert_worker() -> None:
    global _worker_started
    with _worker_lock:
        _stop_event.set()
        _worker_started = False
