from __future__ import annotations

from urllib.parse import quote_plus

import psycopg
from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from app.core.settings import get_settings
from app.services.network_manager import (
    apply_host_network_config,
    check_port_conflicts,
    confirm_host_network_change,
    ensure_network_schema,
    read_host_network,
    read_host_network_result,
    run_network_diagnostic,
    sync_dynamic_host_ip,
    sync_os_firewall,
    update_omnipbx_ports,
)
from app.services.security import app_security_status, list_app_bans
from app.services.setup import get_system_settings
from app.services.system_tools import list_security_rules
from app.web import render_template


router = APIRouter(tags=["network"])
settings = get_settings()


@router.get("/network", response_class=HTMLResponse)
async def network_page(request: Request) -> HTMLResponse:
    with psycopg.connect(settings.db_dsn, autocommit=True) as conn:
        ensure_network_schema(conn)
        sys_settings = get_system_settings(conn)
        rules = list_security_rules(conn)
        bans = list_app_bans(conn)
        sec_status = app_security_status(conn)

    host_net = read_host_network()
    host_res = read_host_network_result()
    ports_to_check = [
        ("tcp", settings.public_http_port),
        ("tcp", settings.public_https_port),
        ("udp", settings.sip_port),
        ("tcp", 8089),
        ("udp", settings.turn_port),
    ]
    port_status = check_port_conflicts(ports_to_check)
    return render_template(
        request,
        "network/index.html",
        page_title="Network & Firewall",
        page_description="Dynamic host IP sync, DHCP/Static NIC management, ports, OS firewall, and diagnostics.",
        active_nav="/network",
        page_css=["/static/css/users.css"],
        host_net=host_net,
        host_res=host_res,
        system_settings=sys_settings,
        port_status=port_status,
        app_settings=settings,
        security_rules=rules,
        security_bans=bans,
        security_status=sec_status,
        notice=request.query_params.get("notice", ""),
        error=request.query_params.get("error", ""),
    )


@router.post("/network/tracking-mode")
async def update_tracking_mode(
    ip_tracking_mode: str = Form("auto"),
    ip_whitelist_strict: str = Form(""),
) -> RedirectResponse:
    mode = "auto" if ip_tracking_mode == "auto" else "manual"
    strict = ip_whitelist_strict.lower() in {"1", "true", "on", "yes"}
    with psycopg.connect(settings.db_dsn, autocommit=True) as conn:
        ensure_network_schema(conn)
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE system_settings SET ip_tracking_mode = %s, ip_whitelist_strict = %s, updated_at = NOW() WHERE id = 1",
                (mode, strict),
            )
        if mode == "auto":
            sync_dynamic_host_ip(conn, force=True)
    return RedirectResponse(url="/network?notice=" + quote_plus(f"IP tracking set to {mode}; strict whitelist={'ON' if strict else 'OFF'}."), status_code=303)


@router.post("/network/sync-now")
async def sync_now() -> RedirectResponse:
    with psycopg.connect(settings.db_dsn, autocommit=True) as conn:
        res = sync_dynamic_host_ip(conn, force=True)
    msg = f"Synced IP: {res.get('new_ip') or res.get('ip') or res.get('reason')}"
    return RedirectResponse(url="/network?notice=" + quote_plus(msg), status_code=303)


@router.post("/network/apply-ip")
async def apply_ip(
    interface: str = Form(...),
    mode: str = Form("dhcp"),
    ip_address: str = Form(""),
    prefix_len: int = Form(24),
    gateway: str = Form(""),
    dns_servers: str = Form("8.8.8.8,1.1.1.1"),
) -> RedirectResponse:
    dns_list = [d.strip() for d in dns_servers.replace(";", ",").split(",") if d.strip()]
    apply_host_network_config(
        interface=interface,
        mode=mode,
        ip_address=ip_address,
        prefix_len=prefix_len,
        gateway=gateway,
        dns_servers=dns_list,
        confirm_timeout=60,
    )
    return RedirectResponse(
        url="/network?notice=" + quote_plus("Network change queued on host (60s auto-rollback active). Click Confirm after reconnecting."),
        status_code=303,
    )


@router.post("/network/confirm-ip")
async def confirm_ip() -> RedirectResponse:
    confirm_host_network_change()
    return RedirectResponse(url="/network?notice=" + quote_plus("Host network change confirmed; rollback cancelled."), status_code=303)


@router.post("/network/ports")
async def save_ports(
    public_http_port: int = Form(80),
    public_https_port: int = Form(443),
    sip_port: int = Form(5060),
    wss_port: int = Form(8089),
    rtp_start: int = Form(10000),
    rtp_end: int = Form(10500),
    turn_port: int = Form(3478),
) -> RedirectResponse:
    with psycopg.connect(settings.db_dsn, autocommit=True) as conn:
        res = update_omnipbx_ports(
            conn,
            http_port=public_http_port,
            https_port=public_https_port,
            sip_port=sip_port,
            wss_port=wss_port,
            rtp_start=rtp_start,
            rtp_end=rtp_end,
            turn_port=turn_port,
        )
    if res.get("ok"):
        return RedirectResponse(url="/network?notice=" + quote_plus("Ports updated across .env, Caddyfile, and Docker containers."), status_code=303)
    return RedirectResponse(url="/network?error=" + quote_plus(str(res.get("output") or "Failed to update ports.")), status_code=303)


@router.post("/network/firewall")
async def firewall_sync(action: str = Form("enable")) -> RedirectResponse:
    enable = action != "disable"
    with psycopg.connect(settings.db_dsn, autocommit=True) as conn:
        sync_os_firewall(conn, enable=enable)
    return RedirectResponse(url="/network?notice=" + quote_plus(f"OS firewall {'sync queued' if enable else 'disable queued'}."), status_code=303)


@router.post("/network/diagnostic")
async def network_diagnostic(
    kind: str = Form("ping"),
    target: str = Form(""),
    port: int = Form(0),
) -> JSONResponse:
    return JSONResponse(run_network_diagnostic(kind, target, port))
