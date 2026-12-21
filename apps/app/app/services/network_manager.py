"""Dynamic host network detection, IP auto-sync, port management, and diagnostics."""
from __future__ import annotations

import ipaddress
import json
import os
import re
import socket
import subprocess
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row

from app.core.settings import get_settings
from app.services.setup import get_system_settings, render_caddyfile, write_caddyfile


_SYNC_THREAD_STARTED = False
_SYNC_LOCK = threading.Lock()


def ensure_network_schema(connection: psycopg.Connection) -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            ALTER TABLE system_settings
            ADD COLUMN IF NOT EXISTS ip_tracking_mode VARCHAR(16) NOT NULL DEFAULT 'auto',
            ADD COLUMN IF NOT EXISTS ip_whitelist_strict BOOLEAN NOT NULL DEFAULT FALSE
            """
        )


def _runtime_path(name: str) -> Path:
    return Path(get_settings().runtime_dir) / name


def read_host_network() -> dict[str, Any]:
    path = _runtime_path("host_network.json")
    if not path.exists():
        return {"available": False, "os": "unknown", "ip_address": "", "interfaces": [], "listening_ports": [], "firewall": {"enabled": False}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        data["available"] = True
        data["stale"] = (int(time.time()) - int(data.get("updated_at") or 0)) > 30
        return data
    except Exception as exc:
        return {"available": False, "error": str(exc), "interfaces": [], "listening_ports": [], "firewall": {"enabled": False}}


def read_host_network_result() -> dict[str, Any] | None:
    path = _runtime_path("host_network_result.json")
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _write_host_request(payload: dict[str, Any]) -> None:
    path = _runtime_path("host_network_request.json")
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    tmp.replace(path)


def _is_valid_ipv4(value: str) -> bool:
    try:
        ipaddress.IPv4Address(value.strip())
        return True
    except Exception:
        return False


def _update_env_file(updates: dict[str, str]) -> bool:
    env_path = Path(get_settings().host_project_path) / "deploy" / ".env"
    if not env_path.exists():
        return False
    lines = env_path.read_text(encoding="utf-8").splitlines()
    seen: set[str] = set()
    new_lines: list[str] = []
    for line in lines:
        if "=" in line and not line.lstrip().startswith("#"):
            key = line.split("=", 1)[0].strip()
            if key in updates:
                new_lines.append(f"{key}={updates[key]}")
                seen.add(key)
                continue
        new_lines.append(line)
    for key, val in updates.items():
        if key not in seen:
            new_lines.append(f"{key}={val}")
    env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
    return True


def _recreate_compose_services(services: list[str]) -> tuple[bool, str]:
    deploy_dir = Path(get_settings().host_project_path) / "deploy"
    if not (deploy_dir / "compose.yaml").exists():
        return False, "compose.yaml not found."
    cmd = ["docker", "compose", "-f", "compose.yaml"]
    if (deploy_dir / "compose.dev.yaml").exists():
        cmd.extend(["-f", "compose.dev.yaml"])
    cmd.extend(["up", "-d", *services])
    try:
        proc = subprocess.run(cmd, cwd=str(deploy_dir), capture_output=True, text=True, timeout=60, check=False)
        return proc.returncode == 0, (proc.stdout + "\n" + proc.stderr).strip()
    except Exception as exc:
        return False, str(exc)


def _build_public_url(ssl_mode: str, host: str, https_port: int, http_port: int) -> str:
    if not host:
        return ""
    if ssl_mode == "http":
        return f"http://{host}" if http_port == 80 else f"http://{host}:{http_port}"
    return f"https://{host}" if https_port == 443 else f"https://{host}:{https_port}"


def sync_dynamic_host_ip(connection: psycopg.Connection, *, force: bool = False) -> dict[str, Any]:
    with _SYNC_LOCK:
        host_net = read_host_network()
        detected_ip = (host_net.get("ip_address") or "").strip()
        if not detected_ip or not _is_valid_ipv4(detected_ip):
            return {"changed": False, "reason": "No host IP detected yet."}

        system_settings = get_system_settings(connection)
        tracking_mode = (system_settings.get("ip_tracking_mode") or "auto").strip()
        current_host = (system_settings.get("external_host") or "").strip()

        if tracking_mode != "auto" and not force:
            return {"changed": False, "reason": "Manual IP tracking mode active."}

        if detected_ip == current_host and not force:
            return {"changed": False, "ip": detected_ip}

        settings = get_settings()
        ssl_mode = system_settings.get("ssl_mode") or "internal_local"
        public_url = _build_public_url(ssl_mode, detected_ip, settings.public_https_port, settings.public_http_port)

        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE system_settings
                SET external_host = %(host)s,
                    public_base_url = %(url)s,
                    updated_at = NOW()
                WHERE id = 1
                """,
                {"host": detected_ip, "url": public_url},
            )

        updated_settings = get_system_settings(connection)
        write_caddyfile(render_caddyfile(updated_settings))
        _update_env_file({
            "OMNIPBX_TURN_REALM": detected_ip,
            "OMNIPBX_TURN_EXTERNAL_IP": detected_ip,
        })
        _recreate_compose_services(["turn"])
        try:
            subprocess.run(["asterisk", "-rx", "pjsip reload"], capture_output=True, timeout=5, check=False)
        except Exception:
            pass
        return {"changed": True, "old_ip": current_host, "new_ip": detected_ip, "public_url": public_url}


def start_network_sync_worker() -> None:
    global _SYNC_THREAD_STARTED
    if _SYNC_THREAD_STARTED:
        return
    _SYNC_THREAD_STARTED = True

    def _loop() -> None:
        settings = get_settings()
        while True:
            try:
                with psycopg.connect(settings.db_dsn, autocommit=True) as conn:
                    ensure_network_schema(conn)
                    sync_dynamic_host_ip(conn)
            except Exception:
                pass
            time.sleep(15)

    threading.Thread(target=_loop, daemon=True, name="omnipbx-network-sync").start()


def apply_host_network_config(
    *,
    interface: str,
    mode: str,
    ip_address: str = "",
    prefix_len: int = 24,
    gateway: str = "",
    dns_servers: list[str] | None = None,
    confirm_timeout: int = 60,
) -> dict[str, Any]:
    _write_host_request({
        "action": "set_network",
        "interface": interface.strip(),
        "mode": mode.strip().lower(),
        "ip_address": ip_address.strip(),
        "prefix_len": int(prefix_len),
        "gateway": gateway.strip(),
        "dns_servers": [d.strip() for d in (dns_servers or []) if d.strip()],
        "confirm_timeout": int(confirm_timeout),
        "requested_at": int(time.time()),
    })
    return {"queued": True, "confirm_timeout": confirm_timeout}


def confirm_host_network_change() -> dict[str, Any]:
    path = _runtime_path("host_network_confirm.json")
    path.write_text(json.dumps({"confirmed_at": int(time.time())}), encoding="utf-8")
    return {"confirmed": True}


def check_port_conflicts(ports_to_check: list[tuple[str, int]]) -> list[dict[str, Any]]:
    host_net = read_host_network()
    listening = host_net.get("listening_ports") or []
    results: list[dict[str, Any]] = []
    for proto, port in ports_to_check:
        matches = [p for p in listening if int(p.get("port") or 0) == int(port) and proto in str(p.get("proto") or "").lower()]
        in_use_by = ", ".join(sorted({str(m.get("process") or "in-use") for m in matches})) if matches else ""
        is_omnipbx = "docker-proxy" in in_use_by or "omnipbx" in in_use_by
        results.append({
            "proto": proto,
            "port": int(port),
            "in_use": bool(matches),
            "is_omnipbx": is_omnipbx,
            "process": in_use_by or "Available",
        })
    return results


def update_omnipbx_ports(
    connection: psycopg.Connection,
    *,
    http_port: int,
    https_port: int,
    sip_port: int,
    wss_port: int,
    rtp_start: int,
    rtp_end: int,
    turn_port: int,
) -> dict[str, Any]:
    _update_env_file({
        "OMNIPBX_PUBLIC_HTTP_PORT": str(http_port),
        "OMNIPBX_PUBLIC_HTTPS_PORT": str(https_port),
        "ASTERISK_SIP_PORT": str(sip_port),
        "ASTERISK_HTTPS_PORT": str(wss_port),
        "ASTERISK_RTP_START": str(rtp_start),
        "ASTERISK_RTP_END": str(rtp_end),
        "OMNIPBX_TURN_PORT": str(turn_port),
    })
    with connection.cursor() as cursor:
        cursor.execute(
            """
            UPDATE system_settings
            SET sip_port = %(sip)s, rtp_start = %(rtp_s)s, rtp_end = %(rtp_e)s, updated_at = NOW()
            WHERE id = 1
            """,
            {"sip": sip_port, "rtp_s": rtp_start, "rtp_e": rtp_end},
        )
    # Update Caddyfile with new ports
    os.environ["OMNIPBX_PUBLIC_HTTP_PORT"] = str(http_port)
    os.environ["OMNIPBX_PUBLIC_HTTPS_PORT"] = str(https_port)
    get_settings.cache_clear()
    write_caddyfile(render_caddyfile(get_system_settings(connection)))
    ok, output = _recreate_compose_services(["caddy", "app", "turn"])
    return {"ok": ok, "output": output}


def sync_os_firewall(connection: psycopg.Connection, *, enable: bool = True) -> dict[str, Any]:
    settings = get_settings()
    blocked_ips: list[str] = []
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute("SELECT value FROM advanced_security_rules WHERE rule_type = 'ip_blocklist' AND enabled = TRUE")
        blocked_ips = [str(r["value"]) for r in cursor.fetchall()]

    _write_host_request({
        "action": "sync_firewall",
        "enable": enable,
        "tcp_ports": [22, settings.public_http_port, settings.public_https_port, 8089, settings.turn_port],
        "udp_ports": [str(settings.sip_port), str(settings.turn_port), f"{settings.rtp_start}:{settings.rtp_end}", f"{settings.turn_min_port}:{settings.turn_max_port}"],
        "blocked_ips": blocked_ips,
        "requested_at": int(time.time()),
    })
    return {"queued": True}


def run_network_diagnostic(kind: str, target: str = "", port: int = 0) -> dict[str, Any]:
    kind = kind.strip().lower()
    target = target.strip()
    if kind == "public_ip":
        for url in ("https://api.ipify.org", "https://ifconfig.me/ip"):
            try:
                with urllib.request.urlopen(url, timeout=4) as resp:
                    ip = resp.read().decode("utf-8").strip()
                    if _is_valid_ipv4(ip):
                        return {"ok": True, "output": f"Detected Public WAN IP: {ip}"}
            except Exception:
                continue
        return {"ok": False, "output": "Unable to detect Public WAN IP (no internet or blocked)."}

    if kind == "ping" and target:
        proc = subprocess.run(["ping", "-c", "3", "-W", "2", target], capture_output=True, text=True, timeout=10, check=False)
        return {"ok": proc.returncode == 0, "output": (proc.stdout or proc.stderr).strip()}

    if kind == "dns" and target:
        try:
            addrs = sorted({info[4][0] for info in socket.getaddrinfo(target, None)})
            return {"ok": True, "output": f"{target} -> {', '.join(addrs)}"}
        except Exception as exc:
            return {"ok": False, "output": str(exc)}

    if kind == "tcp" and target and port > 0:
        try:
            with socket.create_connection((target, port), timeout=4):
                return {"ok": True, "output": f"TCP {target}:{port} is reachable."}
        except Exception as exc:
            return {"ok": False, "output": f"TCP {target}:{port} failed: {exc}"}

    if kind == "turn_test":
        settings = get_settings()
        try:
            with socket.create_connection(("turn", settings.turn_port), timeout=3):
                return {"ok": True, "output": f"TURN TCP port {settings.turn_port} is reachable internally."}
        except Exception as exc:
            return {"ok": False, "output": f"TURN check failed: {exc}"}

    return {"ok": False, "output": "Invalid diagnostic parameters."}
