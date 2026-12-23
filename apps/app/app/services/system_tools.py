from __future__ import annotations

import os
import shutil
import socket
import subprocess
import time
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

from app.core.settings import get_settings
from app.services.security import app_security_status, list_app_bans
from app.services.setup import get_internal_root_ca_path, get_system_settings


ASTERISK_ALLOWED_PREFIXES = (
    "core show",
    "core reload",
    "dialplan show",
    "dialplan reload",
    "pjsip show",
    "pjsip reload",
    "queue show",
    "module show",
    "logger rotate",
)

LOG_FILES = {
    "asterisk": Path("/var/log/asterisk/full"),
    "asterisk_messages": Path("/var/log/asterisk/messages"),
    "security": Path("/var/log/omnipbx/security.log"),
    "app": Path("/var/log/omnipbx/app.log"),
}

_CPU_PREVIOUS_SAMPLE: dict[str, float] | None = None


def collect_system_usage() -> dict[str, object]:
    cpu = _cpu_percent()
    memory = _memory_percent()
    disk = shutil.disk_usage("/")
    load = os.getloadavg() if hasattr(os, "getloadavg") else (0.0, 0.0, 0.0)
    pressure = _system_pressure(load)
    return {
        "cpu": cpu,
        "ram": memory["percent"],
        "disk": round((disk.used / disk.total) * 100, 1) if disk.total else 0,
        "disk_free": _bytes_label(disk.free),
        "disk_used": _bytes_label(disk.used),
        "disk_total": _bytes_label(disk.total),
        "ram_used": memory["used_label"],
        "ram_total": memory["total_label"],
        "load": ", ".join(f"{value:.2f}" for value in load),
        "system_pressure": pressure["label"],
        "system_pressure_detail": pressure["detail"],
        "uptime": _uptime_label(),
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }


def build_advanced_snapshot(connection: psycopg.Connection) -> dict[str, object]:
    system_settings = get_system_settings(connection)
    return {
        "usage": collect_system_usage(),
        "logs": read_logs(),
        "asterisk": {
            "suggested_commands": [
                "core show channels concise",
                "pjsip show endpoints",
                "pjsip show registrations",
                "queue show",
                "dialplan show omnipbx-internal",
            ],
        },
        "network": collect_network_snapshot(connection),
        "ssl": collect_ssl_snapshot(connection, system_settings),
        "security_rules": list_security_rules(connection),
        "security_bans": list_app_bans(connection),
        "app_security": app_security_status(connection),
        "custom_config": get_custom_config(connection),
        "services": collect_service_snapshot(connection),
    }


def collect_ssl_snapshot(connection: psycopg.Connection, system_settings: dict | None = None) -> dict[str, object]:
    settings = get_settings()
    system_settings = system_settings or get_system_settings(connection)
    ssl_mode = system_settings.get("ssl_mode") or "http"
    external_host = system_settings.get("external_host") or ""
    public_base_url = system_settings.get("public_base_url") or ""
    caddyfile_path = Path(settings.caddyfile_path)
    root_ca_path = get_internal_root_ca_path()
    if ssl_mode == "http":
        label = "HTTP only"
        detail = "Browser phone needs HTTPS. Set LAN IP or domain SSL before using Webphone."
        auto_renewal = "Off"
    elif ssl_mode == "internal_local":
        label = "LAN SSL"
        detail = "Caddy creates a local certificate for the LAN IP/domain. Users may need to trust the local certificate once."
        auto_renewal = "Local certificates are short-lived and renewed automatically."
    elif ssl_mode == "custom_certificate":
        label = "Custom certificate"
        detail = "Caddy uses the certificate files mounted into the app."
        auto_renewal = "Managed outside OmniPBX."
    else:
        label = "Public SSL"
        detail = "Caddy manages public HTTPS certificates automatically when DNS and ports point to this PBX."
        auto_renewal = "On"
    return {
        "settings": system_settings,
        "mode_label": label,
        "detail": detail,
        "public_base_url": public_base_url,
        "external_host": external_host,
        "caddyfile_path": str(caddyfile_path),
        "caddyfile_exists": caddyfile_path.exists(),
        "root_ca_path": str(root_ca_path),
        "root_ca_available": root_ca_path.exists(),
        "auto_renewal": auto_renewal,
        "https_port": settings.public_https_port,
        "http_port": settings.public_http_port,
    }


def read_logs(
    source: str = "asterisk",
    *,
    limit: int = 120,
    keyword: str = "",
    level: str = "ALL",
    connection: psycopg.Connection | None = None,
) -> dict[str, object]:
    limit = max(10, min(int(limit or 120), 1000))
    keyword = keyword.strip().lower()
    level_filter = (level or "ALL").strip().upper()
    if level_filter == "WARNING":
        level_filter = "WARN"

    tz_name = _system_timezone(connection)
    raw_lines: list[str] = []
    path_label = ""
    available = True

    if source == "app":
        path_label = "Docker stdout/stderr (omnipbx-app)"
        try:
            completed = subprocess.run(
                ["docker", "logs", "omnipbx-app", "--tail", str(min(limit * 3, 2500))],
                capture_output=True,
                text=True,
                check=False,
                timeout=6,
            )
            raw = (completed.stdout + "\n" + completed.stderr).splitlines()
            raw_lines = [_strip_ansi(l) for l in raw if _strip_ansi(l).strip()]
        except Exception:
            raw_lines = []
    elif source == "security":
        path_label = "app_security_bans (database)"
        if connection:
            try:
                with connection.cursor(row_factory=dict_row) as cursor:
                    cursor.execute(
                        "SELECT id, subject_type, subject_value, reason, failed_attempts, banned_until, enabled, created_at "
                        "FROM app_security_bans ORDER BY created_at DESC LIMIT %s",
                        (limit,)
                    )
                    for row in cursor.fetchall():
                        state = "ACTIVE" if row["enabled"] else "EXPIRED"
                        ts_str = row["created_at"].strftime("%Y-%m-%d %H:%M:%S") if row.get("created_at") else "-"
                        raw_lines.append(
                            f"[{ts_str}] SECURITY [{state}] {row['subject_type']}='{row['subject_value']}' - {row['reason']} (attempts: {row['failed_attempts']})"
                        )
            except Exception:
                pass
        sec_path = LOG_FILES.get("security", Path("/var/log/omnipbx/security.log"))
        raw_lines.extend(_strip_ansi(l) for l in _tail_file(sec_path, limit=limit))
        if not raw_lines:
            raw_lines.append(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] INFO Security monitor active. No blocked IPs or failed login bans at this time.")
    else:
        path = LOG_FILES.get(source) or (LOG_FILES["asterisk_messages"] if source == "asterisk_messages" else LOG_FILES["asterisk"])
        if not path.exists() and source in ("asterisk", "asterisk_messages"):
            path = LOG_FILES["asterisk_messages"] if LOG_FILES["asterisk_messages"].exists() else LOG_FILES["asterisk"]
        path_label = str(path)
        available = path.exists()
        raw_lines = [_strip_ansi(l) for l in _tail_file(path, limit=min(limit * 4, 3000))]

    parsed_all = [_parse_log_line(line, tz_name=tz_name) for line in raw_lines if line.strip()]
    if keyword:
        parsed_all = [
            e for e in parsed_all
            if keyword in e["message"].lower() or keyword in e["level"].lower() or keyword in e["time"].lower()
        ]

    counts = {
        "total": len(parsed_all),
        "error": sum(1 for e in parsed_all if e["level"] == "ERROR"),
        "warn": sum(1 for e in parsed_all if e["level"] == "WARN"),
        "notice": sum(1 for e in parsed_all if e["level"] == "NOTICE"),
        "info": sum(1 for e in parsed_all if e["level"] == "INFO"),
    }

    if level_filter not in ("", "ALL"):
        parsed_all = [e for e in parsed_all if e["level"] == level_filter]

    entries = list(reversed(parsed_all[-limit:]))
    clean_lines = [f"[{e['time']}] {e['level']}: {e['message']}" for e in entries]
    return {
        "source": source,
        "path": path_label,
        "lines": clean_lines,
        "entries": entries,
        "counts": counts,
        "timezone": tz_name,
        "available": available,
    }


def run_asterisk_cli(command: str) -> dict[str, object]:
    cleaned = " ".join((command or "").strip().split())
    if not cleaned:
        return {"ok": False, "output": "Enter an Asterisk command."}
    if not any(cleaned.startswith(prefix) for prefix in ASTERISK_ALLOWED_PREFIXES):
        return {
            "ok": False,
            "output": "Command not allowed here. Use show, reload, queue, module, or logger commands.",
        }
    completed = subprocess.run(["asterisk", "-rx", cleaned], capture_output=True, text=True, check=False, timeout=8)
    output = completed.stdout.strip() or completed.stderr.strip() or "No output."
    return {"ok": completed.returncode == 0, "command": cleaned, "output": output}


def collect_network_snapshot(connection: psycopg.Connection) -> dict[str, object]:
    settings = get_settings()
    rows = get_network_settings(connection)
    local_ip = _local_ip()
    ip_note = "Detected from OmniPBX container"
    ports = [
        {"label": "SIP", "port": settings.sip_port, "protocol": "udp"},
        {"label": "Web", "port": settings.http_port, "protocol": "tcp"},
        {"label": "Public HTTP", "port": settings.public_http_port, "protocol": "tcp"},
        {"label": "Public HTTPS", "port": settings.public_https_port, "protocol": "tcp"},
    ]
    return {
        "hostname": socket.gethostname(),
        "local_ip": local_ip,
        "local_ip_note": ip_note,
        "settings": rows,
        "ports": ports,
    }


def run_network_check(host: str, port: int | None = None) -> dict[str, object]:
    host = (host or "").strip()
    if not host:
        return {"ok": False, "output": "Enter a host or IP."}
    if port:
        started = time.monotonic()
        try:
            with socket.create_connection((host, int(port)), timeout=4):
                elapsed = round((time.monotonic() - started) * 1000)
                return {"ok": True, "output": f"{host}:{port} is reachable in {elapsed} ms."}
        except OSError as exc:
            return {"ok": False, "output": f"{host}:{port} is not reachable: {exc}"}
    try:
        resolved = socket.gethostbyname(host)
        return {"ok": True, "output": f"{host} resolves to {resolved}."}
    except OSError as exc:
        return {"ok": False, "output": f"DNS lookup failed: {exc}"}


def collect_service_snapshot(connection: psycopg.Connection) -> dict[str, object]:
    security = app_security_status(connection)
    return {
        "protection": security,
        "firewall": {
            "installed": True,
            "ok": True,
            "output": "Ports are controlled by Docker Compose. OmniPBX blocks web access inside the app with IP allow/block rules.",
        },
    }


def list_security_rules(connection: psycopg.Connection) -> list[dict]:
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """
            SELECT id, rule_type, value, note, enabled, TO_CHAR(created_at, 'YYYY-MM-DD HH24:MI:SS') AS created_at
            FROM advanced_security_rules
            ORDER BY rule_type, value
            """
        )
        return [dict(row) for row in cursor.fetchall()]


def save_security_rule(connection: psycopg.Connection, *, rule_type: str, value: str, note: str = "", enabled: bool = True) -> None:
    if rule_type not in {"number_block", "ip_whitelist", "ip_blocklist", "admin_user_block", "mac_block"}:
        raise ValueError("Unknown rule type.")
    value = value.strip()
    if not value:
        raise ValueError("Rule value is required.")
    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO advanced_security_rules (rule_type, value, note, enabled)
            VALUES (%(rule_type)s, %(value)s, %(note)s, %(enabled)s)
            ON CONFLICT (rule_type, value) DO UPDATE
            SET note = EXCLUDED.note, enabled = EXCLUDED.enabled, updated_at = NOW()
            """,
            {"rule_type": rule_type, "value": value, "note": note.strip() or None, "enabled": enabled},
        )


def delete_security_rule(connection: psycopg.Connection, rule_id: int) -> bool:
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute("DELETE FROM advanced_security_rules WHERE id = %(id)s RETURNING id", {"id": rule_id})
        return bool(cursor.fetchone())


def get_custom_config(connection: psycopg.Connection) -> dict[str, dict]:
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute("SELECT config_key, content, enabled, updated_at FROM advanced_custom_config ORDER BY config_key")
        return {row["config_key"]: dict(row) for row in cursor.fetchall()}


def save_custom_config(connection: psycopg.Connection, *, config_key: str, content: str, enabled: bool) -> None:
    if config_key not in {"pjsip", "dialplan"}:
        raise ValueError("Unknown custom config type.")
    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO advanced_custom_config (config_key, content, enabled, updated_at)
            VALUES (%(config_key)s, %(content)s, %(enabled)s, NOW())
            ON CONFLICT (config_key) DO UPDATE
            SET content = EXCLUDED.content, enabled = EXCLUDED.enabled, updated_at = NOW()
            """,
            {"config_key": config_key, "content": content, "enabled": enabled},
        )


def get_network_settings(connection: psycopg.Connection) -> dict:
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute("SELECT trusted_ips, blocked_ips, open_ports, note FROM advanced_network_settings WHERE id = 1")
        row = cursor.fetchone()
    return dict(row) if row else {"trusted_ips": "", "blocked_ips": "", "open_ports": "", "note": ""}


def save_network_settings(connection: psycopg.Connection, *, trusted_ips: str = "", blocked_ips: str = "", open_ports: str = "", note: str = "") -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO advanced_network_settings (id, trusted_ips, blocked_ips, open_ports, note, updated_at)
            VALUES (1, %(trusted_ips)s, %(blocked_ips)s, %(open_ports)s, %(note)s, NOW())
            ON CONFLICT (id) DO UPDATE
            SET trusted_ips = EXCLUDED.trusted_ips,
                blocked_ips = EXCLUDED.blocked_ips,
                open_ports = EXCLUDED.open_ports,
                note = EXCLUDED.note,
                updated_at = NOW()
            """,
            {"trusted_ips": trusted_ips, "blocked_ips": blocked_ips, "open_ports": open_ports, "note": note},
        )


def _cpu_percent() -> float:
    cgroup = _read_cgroup_cpu_sample()
    if cgroup:
        return _cpu_percent_from_cgroup(cgroup)
    first = _read_cpu_times()
    time.sleep(0.25)
    second = _read_cpu_times()
    idle_delta = second["idle"] - first["idle"]
    total_delta = second["total"] - first["total"]
    if total_delta <= 0:
        return 0.0
    return round(100 * (1 - idle_delta / total_delta), 1)


def _cpu_percent_from_cgroup(sample: dict[str, float]) -> float:
    global _CPU_PREVIOUS_SAMPLE
    previous = _CPU_PREVIOUS_SAMPLE
    _CPU_PREVIOUS_SAMPLE = sample
    if not previous:
        fallback = _cpu_percent_from_proc()
        return fallback
    usage_delta = sample["usage_usec"] - previous["usage_usec"]
    time_delta = sample["time"] - previous["time"]
    if usage_delta < 0 or time_delta <= 0:
        return 0.0
    cpu_count = _effective_cpu_count()
    percent = (usage_delta / 1_000_000) / time_delta / cpu_count * 100
    return round(max(0.0, min(100.0, percent)), 1)


def _cpu_percent_from_proc() -> float:
    first = _read_cpu_times()
    time.sleep(0.25)
    second = _read_cpu_times()
    idle_delta = second["idle"] - first["idle"]
    total_delta = second["total"] - first["total"]
    if total_delta <= 0:
        return 0.0
    return round(100 * (1 - idle_delta / total_delta), 1)


def _read_cgroup_cpu_sample() -> dict[str, float] | None:
    path = Path("/sys/fs/cgroup/cpu.stat")
    if not path.exists():
        return None
    try:
        values = {}
        for line in path.read_text(encoding="utf-8").splitlines():
            key, value = line.split(maxsplit=1)
            values[key] = float(value)
        usage_usec = values.get("usage_usec")
    except (OSError, ValueError):
        return None
    if usage_usec is None:
        return None
    return {"usage_usec": usage_usec, "time": time.monotonic()}


def _effective_cpu_count() -> float:
    quota_path = Path("/sys/fs/cgroup/cpu.max")
    if quota_path.exists():
        try:
            quota, period = quota_path.read_text(encoding="utf-8").strip().split()[:2]
            if quota != "max" and float(period) > 0:
                return max(1.0, float(quota) / float(period))
        except (OSError, ValueError):
            pass
    return float(os.cpu_count() or 1)


def _read_cpu_times() -> dict[str, int]:
    parts = Path("/proc/stat").read_text(encoding="utf-8").splitlines()[0].split()[1:]
    values = [int(value) for value in parts]
    idle = values[3] + (values[4] if len(values) > 4 else 0)
    return {"idle": idle, "total": sum(values)}


def _memory_percent() -> dict[str, object]:
    cgroup = _cgroup_memory()
    if cgroup:
        return cgroup
    info = {}
    for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
        key, value = line.split(":", 1)
        info[key] = int(value.strip().split()[0]) * 1024
    total = info.get("MemTotal", 0)
    available = info.get("MemAvailable", 0)
    used = max(0, total - available)
    percent = round((used / total) * 100, 1) if total else 0.0
    return {"percent": percent, "used_label": _bytes_label(used), "total_label": _bytes_label(total)}


def _cgroup_memory() -> dict[str, object] | None:
    current_path = Path("/sys/fs/cgroup/memory.current")
    max_path = Path("/sys/fs/cgroup/memory.max")
    if not current_path.exists() or not max_path.exists():
        return None
    try:
        used = int(current_path.read_text(encoding="utf-8").strip())
        max_raw = max_path.read_text(encoding="utf-8").strip()
        total = int(max_raw) if max_raw != "max" else 0
    except (OSError, ValueError):
        return None
    if total <= 0:
        return None
    percent = round((used / total) * 100, 1)
    return {"percent": percent, "used_label": _bytes_label(used), "total_label": _bytes_label(total)}


def _uptime_label() -> str:
    try:
        seconds = int(float(Path("/proc/uptime").read_text(encoding="utf-8").split()[0]))
    except OSError:
        return "Unknown"
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, _ = divmod(rem, 60)
    if days:
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h {minutes}m"
    return f"{minutes}m"


def _system_pressure(load: tuple[float, float, float]) -> dict[str, str]:
    cores = _effective_cpu_count()
    ratio = load[0] / cores if cores else 0.0
    if ratio < 0.7:
        return {"label": "Normal", "detail": "System has room for calls."}
    if ratio < 1.0:
        return {"label": "Busy", "detail": "System is working harder than usual."}
    return {"label": "High", "detail": "System may feel slow."}


def _tail_file(path: Path, *, limit: int) -> list[str]:
    if not path.exists():
        return []
    try:
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            return handle.readlines()[-limit:]
    except OSError:
        return []


import re as _re
from datetime import datetime as _dt, timezone as _tz
from zoneinfo import ZoneInfo as _ZoneInfo, ZoneInfoNotFoundError as _ZoneInfoNotFoundError

_ANSI_ESCAPE_RE = _re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x9b[0-9;?]*[ -/]*[@-~]")
_MONTH_TS_RE = _re.compile(r"^([A-Z][a-z]{2}\s+\d{1,2}\s+\d{2}:\d{2}:\d{2})$")
_ISO_TS_RE = _re.compile(r"^(\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2})")


def _strip_ansi(value: str) -> str:
    return _ANSI_ESCAPE_RE.sub("", value or "")


def _system_timezone(connection: psycopg.Connection | None) -> str:
    if not connection:
        return "UTC"
    try:
        with connection.cursor() as cur:
            cur.execute("SELECT timezone FROM system_settings WHERE id = 1")
            row = cur.fetchone()
            return str(row[0]).strip() if row and row[0] else "UTC"
    except Exception:
        return "UTC"


def _format_log_time(raw_ts: str, tz_name: str) -> str:
    raw = (raw_ts or "").strip()
    if not raw or raw == "-":
        return "-"
    try:
        tz = _ZoneInfo(tz_name or "UTC")
    except _ZoneInfoNotFoundError:
        tz = _tz.utc
    m_iso = _ISO_TS_RE.match(raw)
    if m_iso:
        try:
            dt = _dt.fromisoformat(m_iso.group(1).replace(" ", "T")).replace(tzinfo=_tz.utc)
            return dt.astimezone(tz).strftime("%Y-%m-%d %H:%M:%S")
        except ValueError:
            return raw
    return raw


def _parse_log_line(line: str, tz_name: str = "UTC") -> dict[str, str]:
    cleaned = _strip_ansi(line).strip()
    timestamp = ""
    message = cleaned
    if cleaned.startswith("[") and "]" in cleaned:
        timestamp, message = cleaned[1:].split("]", 1)
        message = message.strip()

    upper = message.upper()
    if "SECURITY [" in upper:
        level = "SECURITY"
    elif "ERROR" in upper or "CRITICAL" in upper or "TRACEBACK" in upper or "FAILED TO AUTHENTICATE" in upper or "EXCEPTION" in upper:
        level = "ERROR"
    elif "WARNING" in upper or "WARN" in upper:
        level = "WARN"
    elif "NOTICE" in upper:
        level = "NOTICE"
    elif "DEBUG" in upper:
        level = "DEBUG"
    else:
        level = "INFO"

    return {"time": _format_log_time(timestamp, tz_name), "level": level, "message": message or cleaned}


def _local_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("8.8.8.8", 80))
            return sock.getsockname()[0]
    except OSError:
        return "Unknown"




def restart_asterisk_service() -> dict[str, object]:
    """Restart Asterisk PBX telephony core process."""
    try:
        completed = subprocess.run(
            ["asterisk", "-rx", "core restart gracefully"],
            capture_output=True,
            text=True,
            check=False,
            timeout=8,
        )
        if completed.returncode != 0:
            # Fallback to immediate core restart if graceful restart did not return 0
            completed = subprocess.run(
                ["asterisk", "-rx", "core restart now"],
                capture_output=True,
                text=True,
                check=False,
                timeout=8,
            )
        output = completed.stdout.strip() or completed.stderr.strip() or "Asterisk restart completed."
        return {"ok": True, "message": f"Asterisk PBX restarted: {output}"}
    except Exception as exc:
        return {"ok": False, "message": f"Failed to restart Asterisk: {exc}"}


def restart_app_containers() -> dict[str, object]:
    """Restart OmniPBX application and PBX services via Docker."""
    try:
        # Restart omnipbx-app asynchronously so HTTP response finishes cleanly
        subprocess.Popen(
            ["sh", "-c", "sleep 1 && docker restart omnipbx-app"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return {"ok": True, "message": "App restart initiated. The system will be back online in a few seconds."}
    except Exception as exc:
        return {"ok": False, "message": f"Failed to restart app: {exc}"}


def reboot_host_system() -> dict[str, object]:
    """Reboot the underlying host machine via Docker or host trigger."""
    try:
        # Trigger host reboot using container with host pid / privileged capabilities
        subprocess.Popen(
            [
                "sh",
                "-c",
                "sleep 1 && (docker run --rm --privileged --pid=host alpine reboot -f || reboot -f || init 6)",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return {"ok": True, "message": "System reboot initiated. The host machine is restarting."}
    except Exception as exc:
        return {"ok": False, "message": f"Failed to reboot system: {exc}"}


def _bytes_label(value: int | float) -> str:
    size = float(value or 0)
    units = ["B", "KB", "MB", "GB", "TB"]
    unit = units[0]
    for unit in units:
        if size < 1024 or unit == units[-1]:
            break
        size = size / 1024
    if unit == "B":
        return f"{int(size)} {unit}"
    return f"{size:.1f} {unit}"
