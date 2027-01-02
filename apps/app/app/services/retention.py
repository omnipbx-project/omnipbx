from __future__ import annotations

import json
import logging
import os
import shutil
import threading
import time
from pathlib import Path
from urllib import request as urllib_request

import psycopg

from app.core.settings import get_settings

logger = logging.getLogger("omnipbx.retention")

_stop_event = threading.Event()
_worker_lock = threading.Lock()
_worker_started = False


def run_retention_and_alerts_once(connection: psycopg.Connection) -> dict[str, object]:
    enabled = os.environ.get("OMNIPBX_RETENTION_ENABLED", "0").strip().lower() in {"1", "true", "yes", "on"}
    rec_days = max(7, int(os.environ.get("OMNIPBX_RECORDING_RETENTION_DAYS", "90") or "90"))
    cdr_days = max(30, int(os.environ.get("OMNIPBX_CDR_RETENTION_DAYS", "180") or "180"))
    audit_days = max(30, int(os.environ.get("OMNIPBX_AUDIT_RETENTION_DAYS", "90") or "90"))
    disk_warn_pct = max(50, min(98, int(os.environ.get("OMNIPBX_DISK_ALERT_PERCENT", "85") or "85")))

    deleted_recordings = 0
    deleted_cdr = 0
    deleted_audit = 0
    if enabled:
        deleted_recordings = _prune_old_recordings(rec_days)
        with connection.cursor() as cursor:
            try:
                cursor.execute(
                    "DELETE FROM cdr_raw WHERE calldate < NOW() - make_interval(days => %s)",
                    (cdr_days,),
                )
                deleted_cdr = cursor.rowcount
            except Exception:
                pass
            try:
                cursor.execute(
                    "DELETE FROM erp_audit_logs WHERE created_at < NOW() - make_interval(days => %s)",
                    (audit_days,),
                )
                deleted_audit = cursor.rowcount
            except Exception:
                pass

    _rotate_asterisk_logs()

    disk_pct = _disk_usage_percent("/")
    alert_sent = False
    if disk_pct >= disk_warn_pct:
        msg = f"OmniPBX disk usage alert: {disk_pct:.1f}% used (threshold {disk_warn_pct}%)."
        logger.warning(msg)
        alert_sent = _send_webhook_alert("disk_high", msg, {"disk_percent": round(disk_pct, 1)})

    return {
        "retention_enabled": enabled,
        "deleted_recordings": deleted_recordings,
        "deleted_cdr": deleted_cdr,
        "deleted_audit": deleted_audit,
        "disk_percent": round(disk_pct, 1),
        "alert_sent": alert_sent,
    }


def _rotate_asterisk_logs() -> None:
    import subprocess
    try:
        subprocess.run(["asterisk", "-rx", "logger rotate"], capture_output=True, timeout=5, check=False)
    except Exception:
        pass


def _prune_old_recordings(retention_days: int) -> int:
    rec_dir = Path(get_settings().recordings_dir)
    if not rec_dir.is_dir():
        return 0
    cutoff = time.time() - (retention_days * 86400)
    removed = 0
    for path in rec_dir.rglob("*.wav"):
        try:
            if path.is_file() and path.stat().st_mtime < cutoff:
                path.unlink()
                removed += 1
        except OSError:
            continue
    return removed


def _disk_usage_percent(path: str) -> float:
    try:
        usage = shutil.disk_usage(path)
        if usage.total <= 0:
            return 0.0
        return (usage.used / usage.total) * 100.0
    except OSError:
        return 0.0


def _send_webhook_alert(alert_type: str, message: str, meta: dict[str, object]) -> bool:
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


def _retention_loop() -> None:
    settings = get_settings()
    # Initial gentle wait so startup stays instant
    if _stop_event.wait(60.0):
        return
    while not _stop_event.is_set():
        try:
            with psycopg.connect(settings.db_dsn, autocommit=True) as connection:
                result = run_retention_and_alerts_once(connection)
                logger.info("Retention check complete: %s", result)
        except Exception:
            pass
        # Run every 6 hours
        _stop_event.wait(21600.0)


def start_retention_worker() -> None:
    global _worker_started
    with _worker_lock:
        if _worker_started:
            return
        _stop_event.clear()
        threading.Thread(target=_retention_loop, daemon=True, name="omnipbx-retention").start()
        _worker_started = True
    from app.services.pbx_health import start_health_alert_worker
    start_health_alert_worker()


def stop_retention_worker() -> None:
    global _worker_started
    with _worker_lock:
        _stop_event.set()
        _worker_started = False
    from app.services.pbx_health import stop_health_alert_worker
    stop_health_alert_worker()
