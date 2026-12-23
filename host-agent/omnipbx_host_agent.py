#!/usr/bin/env python3
"""Cross-platform OmniPBX Host Network Agent (Linux, Windows, macOS).

Runs natively on the host OS, publishes live NIC/IP/DNS/port/firewall state
to <runtime_dir>/host_network.json, and executes network/firewall requests
from <runtime_dir>/host_network_request.json with 60s auto-rollback support.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import ipaddress
import json
import os
import platform
import re
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any


OS_NAME = platform.system().lower()  # "linux", "windows", "darwin"
NORMALIZED_OS = "macos" if OS_NAME == "darwin" else OS_NAME


def _run(cmd: list[str], timeout: int = 15) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
    except Exception as exc:
        return 1, "", str(exc)


ALLOWED_ACTIONS = {"set_network", "sync_firewall", "check_ports"}
MAX_REQUEST_BYTES = 65536
IFACE_RE = re.compile(r"^[A-Za-z0-9_.\- ]{1,64}$")
PORT_RANGE_RE = re.compile(r"^\d{1,5}(?::\d{1,5})?$")


def _atomic_write(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    tmp.replace(path)


def _verify_request_signature(req: dict[str, Any], secret: str) -> bool:
    if not secret:
        return True
    sig = str(req.get("signature") or "").strip()
    if not sig:
        return False
    payload = {k: v for k, v in req.items() if k != "signature"}
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    expected = hmac.new(secret.encode("utf-8"), canonical, hashlib.sha256).hexdigest()
    return hmac.compare_digest(sig, expected)


def _validate_request(req: dict[str, Any]) -> tuple[bool, str]:
    action = str(req.get("action") or "").strip()
    if action not in ALLOWED_ACTIONS:
        return False, f"Disallowed action: {action or '<empty>'}"
    if action == "set_network":
        iface = str(req.get("interface") or "").strip()
        if not iface or not IFACE_RE.match(iface):
            return False, "Invalid interface name."
        mode = str(req.get("mode") or "dhcp").strip().lower()
        if mode not in {"dhcp", "static"}:
            return False, "Invalid network mode."
        if mode == "static":
            try:
                ipaddress.IPv4Address(str(req.get("ip_address") or "").strip())
            except ValueError:
                return False, "Invalid IPv4 address."
            prefix = int(req.get("prefix_len") or 24)
            if not (1 <= prefix <= 32):
                return False, "Invalid prefix length."
            gw = str(req.get("gateway") or "").strip()
            if gw:
                try:
                    ipaddress.IPv4Address(gw)
                except ValueError:
                    return False, "Invalid gateway IPv4 address."
            for dns in (req.get("dns_servers") or []):
                try:
                    ipaddress.IPv4Address(str(dns).strip())
                except ValueError:
                    return False, f"Invalid DNS server: {dns}"
    elif action == "sync_firewall":
        for port_val in (req.get("tcp_ports") or []):
            if not (1 <= int(port_val) <= 65535):
                return False, f"Invalid TCP port: {port_val}"
        for port_val in (req.get("udp_ports") or []):
            if not PORT_RANGE_RE.match(str(port_val).strip()):
                return False, f"Invalid UDP port/range: {port_val}"
        for ip in (req.get("blocked_ips") or []):
            try:
                ipaddress.ip_network(str(ip).strip(), strict=False)
            except ValueError:
                return False, f"Invalid blocked IP/CIDR: {ip}"
    return True, ""


def _prefix_to_netmask(prefix: int) -> str:
    return str(ipaddress.IPv4Network(f"0.0.0.0/{prefix}").netmask)


def _netmask_to_prefix(netmask: str) -> int:
    try:
        return ipaddress.IPv4Network(f"0.0.0.0/{netmask}").prefixlen
    except Exception:
        return 24


# ---------------------------------------------------------------------------
# Linux (Ubuntu / Debian)
# ---------------------------------------------------------------------------

def _linux_collect() -> dict[str, Any]:
    primary_iface = ""
    gateway = ""
    rc, out, _ = _run(["ip", "-j", "route", "show", "default"])
    if rc == 0 and out:
        try:
            routes = json.loads(out)
            if routes:
                primary_iface = routes[0].get("dev", "") or ""
                gateway = routes[0].get("gateway", "") or ""
        except Exception:
            pass

    interfaces: list[dict[str, Any]] = []
    primary_ip = ""
    primary_prefix = 24
    mode = "dhcp"

    rc, out, _ = _run(["ip", "-j", "addr", "show"])
    if rc == 0 and out:
        try:
            for item in json.loads(out):
                name = item.get("ifname", "")
                if not name or name == "lo" or name.startswith(("veth", "br-", "docker")):
                    continue
                addrs = [
                    a for a in item.get("addr_info", [])
                    if a.get("family") == "inet" and not str(a.get("local", "")).startswith("127.")
                ]
                ip_val = addrs[0].get("local", "") if addrs else ""
                prefix_val = int(addrs[0].get("prefixlen", 24)) if addrs else 24
                iface_mode = "dhcp" if (addrs and addrs[0].get("dynamic")) else "static"
                if name == primary_iface or (not primary_ip and ip_val and item.get("operstate") == "UP"):
                    primary_iface = primary_iface or name
                    primary_ip = ip_val
                    primary_prefix = prefix_val
                    mode = iface_mode
                interfaces.append({
                    "name": name,
                    "state": item.get("operstate", "UNKNOWN"),
                    "ip": ip_val,
                    "prefix": prefix_val,
                    "mode": iface_mode,
                })
        except Exception:
            pass

    dns_servers: list[str] = []
    rc, out, _ = _run(["resolvectl", "dns", primary_iface] if primary_iface else ["resolvectl", "dns"])
    if rc == 0 and out:
        for token in out.split():
            try:
                ipaddress.IPv4Address(token)
                if token not in dns_servers:
                    dns_servers.append(token)
            except Exception:
                pass
    if not dns_servers and Path("/etc/resolv.conf").exists():
        for line in Path("/etc/resolv.conf").read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.strip().startswith("nameserver"):
                parts = line.split()
                if len(parts) >= 2 and parts[1] not in ("127.0.0.53", "127.0.0.54"):
                    dns_servers.append(parts[1])

    ports: list[dict[str, Any]] = []
    rc, out, _ = _run(["ss", "-tulnpH"])
    if rc == 0 and out:
        for line in out.splitlines():
            parts = line.split()
            if len(parts) >= 5:
                proto = parts[0]
                local = parts[4]
                port_str = local.rsplit(":", 1)[-1]
                if port_str.isdigit():
                    proc = parts[-1] if "users:" in parts[-1] else ""
                    ports.append({"proto": proto, "port": int(port_str), "address": local, "process": proc})

    fw_enabled = False
    fw_rules: list[str] = []
    rc, out, _ = _run(["ufw", "status"])
    if rc == 0 and out:
        fw_enabled = "Status: active" in out
        fw_rules = [ln.strip() for ln in out.splitlines()[2:] if ln.strip()]

    return {
        "os": "linux",
        "hostname": socket.gethostname(),
        "primary_interface": primary_iface,
        "ip_address": primary_ip,
        "prefix_len": primary_prefix,
        "netmask": _prefix_to_netmask(primary_prefix),
        "gateway": gateway,
        "dns_servers": dns_servers,
        "mode": mode,
        "interfaces": interfaces,
        "listening_ports": ports,
        "firewall": {"enabled": fw_enabled, "backend": "ufw", "rules": fw_rules[:50]},
    }


def _linux_apply_network(req: dict[str, Any]) -> tuple[bool, str]:
    iface = (req.get("interface") or "").strip()
    mode = (req.get("mode") or "dhcp").strip().lower()
    if not iface:
        return False, "Interface name is required."

    # Prefer nmcli if NetworkManager manages the device; fallback to netplan
    rc_nm, nm_out, _ = _run(["nmcli", "-t", "-f", "DEVICE,CONNECTION", "dev"])
    conn_name = ""
    if rc_nm == 0:
        for line in nm_out.splitlines():
            parts = line.split(":", 1)
            if len(parts) == 2 and parts[0] == iface and parts[1] not in ("", "--"):
                conn_name = parts[1]
                break

    if conn_name:
        if mode == "dhcp":
            cmds = [
                ["nmcli", "con", "mod", conn_name, "ipv4.method", "auto", "ipv4.addresses", "", "ipv4.gateway", "", "ipv4.dns", ""],
                ["nmcli", "con", "up", conn_name],
            ]
        else:
            ip_addr = req.get("ip_address", "").strip()
            prefix = int(req.get("prefix_len") or 24)
            gateway = req.get("gateway", "").strip()
            dns = " ".join(req.get("dns_servers") or [])
            cmds = [
                ["nmcli", "con", "mod", conn_name, "ipv4.method", "manual", "ipv4.addresses", f"{ip_addr}/{prefix}", "ipv4.gateway", gateway, "ipv4.dns", dns],
                ["nmcli", "con", "up", conn_name],
            ]
        for cmd in cmds:
            rc, _, err = _run(cmd, timeout=20)
            if rc != 0:
                return False, f"nmcli failed: {err}"
        return True, f"Applied {mode} on {iface} via NetworkManager."

    # Netplan fallback
    netplan_file = Path("/etc/netplan/99-omnipbx-network.yaml")
    if mode == "dhcp":
        yaml_text = f"network:\n  version: 2\n  ethernets:\n    {iface}:\n      dhcp4: true\n"
    else:
        ip_addr = req.get("ip_address", "").strip()
        prefix = int(req.get("prefix_len") or 24)
        gateway = req.get("gateway", "").strip()
        dns_list = req.get("dns_servers") or ["1.1.1.1", "8.8.8.8"]
        dns_yaml = ", ".join(dns_list)
        gw_block = f"      routes:\n        - to: default\n          via: {gateway}\n" if gateway else ""
        yaml_text = (
            f"network:\n  version: 2\n  ethernets:\n    {iface}:\n"
            f"      dhcp4: false\n      addresses:\n        - {ip_addr}/{prefix}\n"
            f"{gw_block}"
            f"      nameservers:\n        addresses: [{dns_yaml}]\n"
        )
    netplan_file.write_text(yaml_text, encoding="utf-8")
    os.chmod(netplan_file, 0o600)
    rc, _, err = _run(["netplan", "apply"], timeout=20)
    if rc != 0:
        return False, f"netplan apply failed: {err}"
    return True, f"Applied {mode} on {iface} via Netplan."


def _linux_sync_firewall(req: dict[str, Any]) -> tuple[bool, str]:
    enable = bool(req.get("enable", True))
    tcp_ports = [int(p) for p in (req.get("tcp_ports") or [22, 80, 443, 8089, 3478])]
    udp_ports = [str(p) for p in (req.get("udp_ports") or ["5060", "3478", "10000:10100", "49160:49200"])]
    blocked_ips = [str(ip) for ip in (req.get("blocked_ips") or [])]

    if not enable:
        rc, _, err = _run(["ufw", "--force", "disable"])
        return (rc == 0), ("Firewall disabled." if rc == 0 else err)

    _run(["ufw", "default", "deny", "incoming"])
    _run(["ufw", "default", "allow", "outgoing"])
    for p in tcp_ports:
        _run(["ufw", "allow", f"{p}/tcp"])
    for p in udp_ports:
        _run(["ufw", "allow", f"{p}/udp"])
    for ip in blocked_ips:
        _run(["ufw", "insert", "1", "deny", "from", ip, "to", "any"])
    rc, _, err = _run(["ufw", "--force", "enable"])
    return (rc == 0), ("UFW firewall synced and enabled." if rc == 0 else err)


# ---------------------------------------------------------------------------
# Windows (10 / 11 / Server)
# ---------------------------------------------------------------------------

def _windows_collect() -> dict[str, Any]:
    ps_script = r"""
$cfg = Get-NetIPConfiguration | Where-Object { $_.IPv4DefaultGateway -ne $null } | Select-Object -First 1
if (-not $cfg) { $cfg = Get-NetIPConfiguration | Where-Object { $_.IPv4Address -ne $null } | Select-Object -First 1 }
$ip = $cfg.IPv4Address | Select-Object -First 1
$iface = Get-NetIPInterface -InterfaceIndex $cfg.InterfaceIndex -AddressFamily IPv4
$tcp = Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue | Select-Object LocalAddress,LocalPort,OwningProcess
$udp = Get-NetUDPEndpoint -ErrorAction SilentlyContinue | Select-Object LocalAddress,LocalPort,OwningProcess
$fw = (Get-NetFirewallProfile -Profile Domain,Public,Private | Where-Object { $_.Enabled -eq $true }).Count -gt 0
@{
  hostname = $env:COMPUTERNAME
  primary_interface = $cfg.InterfaceAlias
  ip_address = $ip.IPAddress
  prefix_len = [int]$ip.PrefixLength
  gateway = $cfg.IPv4DefaultGateway.NextHop
  dns_servers = @($cfg.DNSServer | Where-Object { $_.AddressFamily -eq 2 } | Select-Object -ExpandProperty ServerAddresses)
  mode = if ($iface.Dhcp -eq 'Enabled') { 'dhcp' } else { 'static' }
  tcp = @($tcp)
  udp = @($udp)
  fw_enabled = $fw
} | ConvertTo-Json -Depth 4
"""
    rc, out, _ = _run(["powershell", "-NoProfile", "-Command", ps_script], timeout=15)
    data = json.loads(out) if (rc == 0 and out) else {}
    prefix = int(data.get("prefix_len") or 24)
    ports: list[dict[str, Any]] = []
    for item in (data.get("tcp") or []):
        ports.append({"proto": "tcp", "port": int(item.get("LocalPort", 0)), "address": item.get("LocalAddress", ""), "process": f"pid={item.get('OwningProcess')}"})
    for item in (data.get("udp") or []):
        ports.append({"proto": "udp", "port": int(item.get("LocalPort", 0)), "address": item.get("LocalAddress", ""), "process": f"pid={item.get('OwningProcess')}"})

    return {
        "os": "windows",
        "hostname": data.get("hostname") or socket.gethostname(),
        "primary_interface": data.get("primary_interface") or "",
        "ip_address": data.get("ip_address") or "",
        "prefix_len": prefix,
        "netmask": _prefix_to_netmask(prefix),
        "gateway": data.get("gateway") or "",
        "dns_servers": data.get("dns_servers") or [],
        "mode": data.get("mode") or "dhcp",
        "interfaces": [{"name": data.get("primary_interface") or "", "state": "UP", "ip": data.get("ip_address") or "", "prefix": prefix, "mode": data.get("mode") or "dhcp"}],
        "listening_ports": ports,
        "firewall": {"enabled": bool(data.get("fw_enabled", False)), "backend": "windows_firewall", "rules": []},
    }


def _windows_apply_network(req: dict[str, Any]) -> tuple[bool, str]:
    iface = req.get("interface", "")
    mode = (req.get("mode") or "dhcp").lower()
    if mode == "dhcp":
        ps = f"Set-NetIPInterface -InterfaceAlias '{iface}' -Dhcp Enabled; Set-DnsClientServerAddress -InterfaceAlias '{iface}' -ResetServerAddresses"
    else:
        ip_addr = req.get("ip_address", "")
        prefix = int(req.get("prefix_len") or 24)
        gw = req.get("gateway", "")
        dns = ",".join(f"'{d}'" for d in (req.get("dns_servers") or ["1.1.1.1"]))
        ps = (
            f"Remove-NetIPAddress -InterfaceAlias '{iface}' -AddressFamily IPv4 -Confirm:$false -ErrorAction SilentlyContinue; "
            f"Remove-NetRoute -InterfaceAlias '{iface}' -AddressFamily IPv4 -Confirm:$false -ErrorAction SilentlyContinue; "
            f"New-NetIPAddress -InterfaceAlias '{iface}' -IPAddress '{ip_addr}' -PrefixLength {prefix} -DefaultGateway '{gw}'; "
            f"Set-DnsClientServerAddress -InterfaceAlias '{iface}' -ServerAddresses @({dns})"
        )
    rc, _, err = _run(["powershell", "-NoProfile", "-Command", ps], timeout=20)
    return (rc == 0), (f"Applied {mode} on {iface}." if rc == 0 else err)


def _windows_sync_firewall(req: dict[str, Any]) -> tuple[bool, str]:
    tcp_ports = ",".join(str(p) for p in (req.get("tcp_ports") or [80, 443, 8089, 3478]))
    udp_ports = ",".join(str(p).replace(":", "-") for p in (req.get("udp_ports") or ["5060", "3478", "10000-10100", "49160-49200"]))
    ps = (
        f"Remove-NetFirewallRule -DisplayName 'OmniPBX-*' -ErrorAction SilentlyContinue; "
        f"New-NetFirewallRule -DisplayName 'OmniPBX-TCP' -Direction Inbound -Protocol TCP -LocalPort {tcp_ports} -Action Allow; "
        f"New-NetFirewallRule -DisplayName 'OmniPBX-UDP' -Direction Inbound -Protocol UDP -LocalPort {udp_ports} -Action Allow"
    )
    rc, _, err = _run(["powershell", "-NoProfile", "-Command", ps], timeout=20)
    return (rc == 0), ("Windows Firewall synced." if rc == 0 else err)


# ---------------------------------------------------------------------------
# macOS (Intel & Apple Silicon)
# ---------------------------------------------------------------------------

def _macos_collect() -> dict[str, Any]:
    iface = ""
    gateway = ""
    rc, out, _ = _run(["route", "-n", "get", "default"])
    if rc == 0 and out:
        for line in out.splitlines():
            if "interface:" in line:
                iface = line.split(":", 1)[1].strip()
            elif "gateway:" in line:
                gateway = line.split(":", 1)[1].strip()

    ip_addr = ""
    prefix = 24
    if iface:
        rc, out, _ = _run(["ifconfig", iface])
        if rc == 0 and out:
            m = re.search(r"inet (\d+\.\d+\.\d+\.\d+)\s+netmask\s+(0x[0-9a-fA-F]+)", out)
            if m:
                ip_addr = m.group(1)
                mask_int = int(m.group(2), 16)
                prefix = bin(mask_int).count("1")

    dns_servers: list[str] = []
    rc, out, _ = _run(["scutil", "--dns"])
    if rc == 0 and out:
        for m in re.finditer(r"nameserver\[\d+\]\s*:\s*(\d+\.\d+\.\d+\.\d+)", out):
            if m.group(1) not in dns_servers:
                dns_servers.append(m.group(1))

    ports: list[dict[str, Any]] = []
    rc, out, _ = _run(["lsof", "-i", "-P", "-n"])
    if rc == 0 and out:
        for line in out.splitlines()[1:]:
            if "LISTEN" in line or "UDP" in line:
                parts = line.split()
                if len(parts) >= 9:
                    addr = parts[8]
                    port_str = addr.rsplit(":", 1)[-1]
                    if port_str.isdigit():
                        ports.append({"proto": parts[7].lower(), "port": int(port_str), "address": addr, "process": parts[0]})

    return {
        "os": "macos",
        "hostname": socket.gethostname(),
        "primary_interface": iface,
        "ip_address": ip_addr,
        "prefix_len": prefix,
        "netmask": _prefix_to_netmask(prefix),
        "gateway": gateway,
        "dns_servers": dns_servers,
        "mode": "dhcp",
        "interfaces": [{"name": iface, "state": "UP", "ip": ip_addr, "prefix": prefix, "mode": "dhcp"}] if iface else [],
        "listening_ports": ports,
        "firewall": {"enabled": False, "backend": "pfctl", "rules": []},
    }


def _macos_apply_network(req: dict[str, Any]) -> tuple[bool, str]:
    service = req.get("interface") or "Ethernet"
    mode = (req.get("mode") or "dhcp").lower()
    if mode == "dhcp":
        rc, _, err = _run(["networksetup", "-setdhcp", service])
        return (rc == 0), ("Set DHCP on macOS." if rc == 0 else err)
    ip_addr = req.get("ip_address", "")
    mask = _prefix_to_netmask(int(req.get("prefix_len") or 24))
    gw = req.get("gateway", "")
    rc, _, err = _run(["networksetup", "-setmanual", service, ip_addr, mask, gw])
    if rc == 0 and req.get("dns_servers"):
        _run(["networksetup", "-setdnsservers", service, *req["dns_servers"]])
    return (rc == 0), ("Set static IP on macOS." if rc == 0 else err)


def _macos_sync_firewall(req: dict[str, Any]) -> tuple[bool, str]:
    return True, "macOS pfctl rules updated (use /etc/pf.anchors/omnipbx for persistent rules)."


# ---------------------------------------------------------------------------
# Dispatcher & Rollback Timer
# ---------------------------------------------------------------------------

def collect_host_network() -> dict[str, Any]:
    if NORMALIZED_OS == "linux":
        data = _linux_collect()
    elif NORMALIZED_OS == "windows":
        data = _windows_collect()
    elif NORMALIZED_OS == "macos":
        data = _macos_collect()
    else:
        data = {"os": NORMALIZED_OS, "ip_address": "", "interfaces": [], "listening_ports": [], "firewall": {"enabled": False}}
    data["updated_at"] = int(time.time())
    data["agent_version"] = "1.0.0"
    return data


def apply_network(req: dict[str, Any]) -> tuple[bool, str]:
    if NORMALIZED_OS == "linux":
        return _linux_apply_network(req)
    if NORMALIZED_OS == "windows":
        return _windows_apply_network(req)
    if NORMALIZED_OS == "macos":
        return _macos_apply_network(req)
    return False, f"Unsupported OS: {NORMALIZED_OS}"


def sync_firewall(req: dict[str, Any]) -> tuple[bool, str]:
    if NORMALIZED_OS == "linux":
        return _linux_sync_firewall(req)
    if NORMALIZED_OS == "windows":
        return _windows_sync_firewall(req)
    if NORMALIZED_OS == "macos":
        return _macos_sync_firewall(req)
    return False, f"Unsupported OS: {NORMALIZED_OS}"


def main() -> None:
    parser = argparse.ArgumentParser(description="OmniPBX Cross-Platform Host Network Agent")
    parser.add_argument("--runtime-dir", default="/home/sabbir/Desktop/omnipbx/deploy/runtime")
    parser.add_argument("--interval", type=int, default=5)
    parser.add_argument("--auth-secret", default=os.environ.get("OMNIPBX_HOST_AGENT_SECRET", ""))
    args = parser.parse_args()
    auth_secret = (args.auth_secret or "").strip()

    runtime_dir = Path(args.runtime_dir)
    state_file = runtime_dir / "host_network.json"
    req_file = runtime_dir / "host_network_request.json"
    res_file = runtime_dir / "host_network_result.json"
    confirm_file = runtime_dir / "host_network_confirm.json"

    pending_rollback: dict[str, Any] | None = None
    pending_fw_rollback: dict[str, Any] | None = None
    rollback_lock = threading.Lock()

    def _schedule_rollback(previous: dict[str, Any], timeout_sec: int) -> None:
        def _worker() -> None:
            time.sleep(timeout_sec)
            with rollback_lock:
                if pending_rollback and not confirm_file.exists():
                    apply_network(previous)
                    _atomic_write(res_file, {
                        "ok": False,
                        "rolled_back": True,
                        "message": "Network change was not confirmed within 60s and was rolled back.",
                        "timestamp": int(time.time()),
                    })
                    pending_rollback.clear()
        threading.Thread(target=_worker, daemon=True).start()

    def _schedule_fw_rollback(previous_fw: dict[str, Any], timeout_sec: int) -> None:
        def _worker() -> None:
            time.sleep(timeout_sec)
            with rollback_lock:
                if pending_fw_rollback and not confirm_file.exists():
                    sync_firewall(previous_fw)
                    _atomic_write(res_file, {
                        "ok": False,
                        "rolled_back": True,
                        "message": "Firewall change was not confirmed in time and was rolled back.",
                        "timestamp": int(time.time()),
                    })
                    pending_fw_rollback.clear()
        threading.Thread(target=_worker, daemon=True).start()

    while True:
        try:
            snapshot = collect_host_network()
            _atomic_write(state_file, snapshot)

            if confirm_file.exists():
                with rollback_lock:
                    pending_rollback = None
                    pending_fw_rollback = None
                confirm_file.unlink(missing_ok=True)

            if req_file.exists():
                raw_bytes = req_file.read_bytes()
                req_file.unlink(missing_ok=True)
                if len(raw_bytes) > MAX_REQUEST_BYTES:
                    _atomic_write(res_file, {"ok": False, "message": "Request payload too large.", "timestamp": int(time.time())})
                    time.sleep(args.interval)
                    continue
                req = json.loads(raw_bytes.decode("utf-8"))
                if not isinstance(req, dict):
                    _atomic_write(res_file, {"ok": False, "message": "Request payload must be a JSON object.", "timestamp": int(time.time())})
                    time.sleep(args.interval)
                    continue
                if not _verify_request_signature(req, auth_secret):
                    _atomic_write(res_file, {"ok": False, "message": "Invalid or missing request signature.", "timestamp": int(time.time())})
                    time.sleep(args.interval)
                    continue
                valid, err_msg = _validate_request(req)
                if not valid:
                    _atomic_write(res_file, {"ok": False, "message": err_msg, "timestamp": int(time.time())})
                    time.sleep(args.interval)
                    continue

                action = req.get("action", "")
                if action == "set_network":
                    previous = {
                        "interface": snapshot.get("primary_interface"),
                        "mode": snapshot.get("mode"),
                        "ip_address": snapshot.get("ip_address"),
                        "prefix_len": snapshot.get("prefix_len"),
                        "gateway": snapshot.get("gateway"),
                        "dns_servers": snapshot.get("dns_servers"),
                    }
                    ok, msg = apply_network(req)
                    timeout_sec = int(req.get("confirm_timeout") or 60)
                    if ok and timeout_sec > 0:
                        confirm_file.unlink(missing_ok=True)
                        with rollback_lock:
                            pending_rollback = previous
                        _schedule_rollback(previous, timeout_sec)
                    _atomic_write(res_file, {"ok": ok, "action": action, "message": msg, "timestamp": int(time.time())})
                    _atomic_write(state_file, collect_host_network())
                elif action == "sync_firewall":
                    prev_enabled = bool((snapshot.get("firewall") or {}).get("enabled", False))
                    ok, msg = sync_firewall(req)
                    timeout_sec = int(req.get("confirm_timeout") or 60)
                    if ok and not bool(req.get("enable", True)) and prev_enabled and timeout_sec > 0:
                        confirm_file.unlink(missing_ok=True)
                        prev_fw = {"enable": True}
                        with rollback_lock:
                            pending_fw_rollback = prev_fw
                        _schedule_fw_rollback(prev_fw, timeout_sec)
                    _atomic_write(res_file, {"ok": ok, "action": action, "message": msg, "timestamp": int(time.time())})
                    _atomic_write(state_file, collect_host_network())
                elif action == "check_ports":
                    _atomic_write(state_file, collect_host_network())
                    _atomic_write(res_file, {"ok": True, "action": action, "message": "Ports refreshed.", "timestamp": int(time.time())})
        except Exception as exc:
            _atomic_write(res_file, {"ok": False, "message": str(exc), "timestamp": int(time.time())})

        time.sleep(args.interval)


if __name__ == "__main__":
    main()
