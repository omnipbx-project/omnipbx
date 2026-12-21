from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from app.api.system import router as system_router
from app.core.db import initialize_schema
from app.core.settings import get_settings
from app.features.admin_accounts.ui import router as admin_accounts_ui_router
# CRM integration temporarily disabled for rebuild
# from app.features.api_push.api import router as api_push_api_router
# from app.features.api_push.ui import router as api_push_ui_router
from app.features.audit_log.ui import router as audit_log_ui_router
from app.features.auto_dialer.ui import router as auto_dialer_ui_router
from app.features.backup_restore.ui import router as backup_restore_ui_router
from app.features.auth.ui import router as auth_ui_router
from app.features.callbacks.api import router as callbacks_api_router
from app.features.callbacks.ui import router as callbacks_ui_router
from app.features.call_records.ui import router as call_records_ui_router
from app.features.call_routing.ui import router as call_routing_ui_router
from app.features.call_logs.api import router as call_logs_api_router
from app.features.call_logs.ui import router as call_logs_ui_router
# from app.features.crm_api.api import router as crm_api_router
from app.features.erp_api.api import router as erp_api_router
from app.features.erp_api.ui import router as erp_ui_router
from app.features.dashboard.ui import router as dashboard_ui_router
from app.features.extensions.api import router as extensions_api_router
from app.features.extensions.ui import router as extensions_ui_router
from app.features.inbound.api import router as inbound_api_router
from app.features.inbound.ui import router as inbound_ui_router
from app.features.ivrs.api import router as ivrs_api_router
from app.features.ivrs.ui import router as ivrs_ui_router
from app.features.live_overview.service import collect_live_overview
from app.features.live_overview.ui import router as live_overview_ui_router
from app.features.queues.api import router as queues_api_router
from app.features.queues.ui import router as queues_ui_router
from app.features.ring_groups.api import router as ring_groups_api_router
from app.features.ring_groups.ui import router as ring_groups_ui_router
from app.features.setup.ui import router as setup_ui_router
from app.features.settings.ui import router as settings_ui_router
from app.features.softphone.api import router as softphone_api_router
from app.features.softphone.ui import router as softphone_ui_router
from app.features.call_quality.ui import router as call_quality_ui_router
from app.features.network.ui import router as network_ui_router
from app.features.status.ui import router as status_ui_router
from app.features.trunks.api import router as trunks_api_router
from app.features.trunks.ui import router as trunks_ui_router
from app.features.welcome_messages.api import router as welcome_messages_api_router
from app.features.welcome_messages.ui import router as welcome_messages_ui_router
from app.features.working_hours.api import router as working_hours_api_router
from app.features.working_hours.ui import router as working_hours_ui_router
from app.services.auto_dialer import start_auto_dialer_worker, stop_auto_dialer_worker
from app.services.asterisk import sync_asterisk_config
# from app.services.api_push import start_api_push_worker
from app.services.auth import AUTH_COOKIE_NAME, has_admin_users, resolve_session
# from app.services.crm_api import is_valid_crm_api_key
from app.services.live_events import live_event_hub
from app.services.permissions import features_for_principal, first_allowed_path, has_feature, required_feature
from app.services.security import request_security_decision
from app.services.call_quality import ensure_call_quality_schema
from app.services.erp_integration import (
    ensure_erp_schema,
    start_erp_missed_sync_worker,
    stop_erp_missed_sync_worker,
)
from app.services.network_manager import ensure_network_schema, start_network_sync_worker, sync_dynamic_host_ip
from app.services.setup import get_system_settings, is_setup_complete, render_caddyfile, write_caddyfile
from app.services.user_management import PHOTO_DIR
import psycopg


settings = get_settings()


@asynccontextmanager
async def lifespan(_: FastAPI):
    initialize_schema()
    with psycopg.connect(settings.db_dsn, autocommit=True) as connection:
        ensure_network_schema(connection)
        ensure_call_quality_schema(connection)
        ensure_erp_schema(connection)
        sync_dynamic_host_ip(connection)
        sync_asterisk_config(connection, reload_config=True)
        write_caddyfile(render_caddyfile(get_system_settings(connection)))
    # start_api_push_worker()  # CRM integration disabled
    start_network_sync_worker()
    live_event_hub.set_snapshot_loader(_collect_live_snapshot)
    live_event_hub.refresh_snapshot_async("startup")
    live_event_hub.start()
    start_auto_dialer_worker()
    start_erp_missed_sync_worker()
    yield
    stop_erp_missed_sync_worker()
    stop_auto_dialer_worker()
    live_event_hub.stop()

app = FastAPI(
    title="OmniPBX",
    version=settings.app_version,
    summary="Portable business PBX built with Asterisk and FastAPI.",
    lifespan=lifespan,
)


def _collect_live_snapshot() -> dict[str, object]:
    with psycopg.connect(settings.db_dsn, autocommit=True) as connection:
        return collect_live_overview(connection)

app.mount("/static", StaticFiles(directory="app/static"), name="static")
app.mount("/user-photos", StaticFiles(directory=str(PHOTO_DIR), check_dir=False), name="user_photos")

app.include_router(setup_ui_router)
app.include_router(settings_ui_router)
app.include_router(auth_ui_router)
app.include_router(admin_accounts_ui_router)
# app.include_router(api_push_api_router)
# app.include_router(api_push_ui_router)
app.include_router(audit_log_ui_router)
app.include_router(auto_dialer_ui_router)
app.include_router(callbacks_api_router)
app.include_router(callbacks_ui_router)
app.include_router(call_records_ui_router)
app.include_router(call_routing_ui_router)
app.include_router(call_logs_api_router)
app.include_router(call_logs_ui_router)
# app.include_router(crm_api_router)
app.include_router(erp_api_router)
app.include_router(erp_ui_router)
app.include_router(dashboard_ui_router)
app.include_router(extensions_api_router)
app.include_router(extensions_ui_router)
app.include_router(inbound_api_router)
app.include_router(inbound_ui_router)
app.include_router(ivrs_api_router)
app.include_router(ivrs_ui_router)
app.include_router(live_overview_ui_router)
app.include_router(queues_api_router)
app.include_router(queues_ui_router)
app.include_router(ring_groups_api_router)
app.include_router(ring_groups_ui_router)
app.include_router(backup_restore_ui_router)
app.include_router(softphone_api_router)
app.include_router(softphone_ui_router)
app.include_router(network_ui_router)
app.include_router(call_quality_ui_router)
app.include_router(status_ui_router)
app.include_router(system_router)
app.include_router(trunks_api_router)
app.include_router(trunks_ui_router)
app.include_router(welcome_messages_api_router)
app.include_router(welcome_messages_ui_router)
app.include_router(working_hours_api_router)
app.include_router(working_hours_ui_router)


@app.middleware("http")
async def setup_guard(request: Request, call_next):
    path = request.url.path
    public_prefixes = ("/static", "/health", "/login", "/forgot-password", "/reset-password")

    if path.startswith(("/static", "/health")) or path == "/favicon.ico":
        return await call_next(request)

    with psycopg.connect(settings.db_dsn, autocommit=True) as connection:
        setup_complete = is_setup_complete(connection)
        admin_ready = has_admin_users(connection)
        if setup_complete and admin_ready:
            security = request_security_decision(connection, request)
            if not security.allowed:
                return PlainTextResponse(security.reason or "Access blocked by OmniPBX security.", status_code=403)
        current_user = resolve_session(connection, request.cookies.get(AUTH_COOKIE_NAME))
        request.state.current_user = current_user
        user_features = features_for_principal(connection, current_user)
        request.state.user_features = user_features

        if not setup_complete or not admin_ready:
            # On a fresh install, only allow setup wizard, static assets, and health checks.
            # We explicitly exclude /login and /forgot-password because they are useless without an admin account.
            if path.startswith(("/setup", "/static", "/health")):
                return await call_next(request)
            return RedirectResponse(url="/setup", status_code=307)

        if path.startswith("/setup"):
            if current_user:
                return await call_next(request)
            return RedirectResponse(url=f"/login?next={path}", status_code=303)

        # Third-party CRM / ERP API routes handle their own mandatory X-API-Key / signed URL auth
        if path.startswith("/api/v1/erp"):
            return await call_next(request)

        # CRM integration API/screen-pop routes disabled
        # if path.startswith("/crm-api"):
        #     ...
        # if path.startswith("/api/call-recordings"):
        #     ...
        # if path == "/api-push/screen-pop/events":
        #     ...

        if path.startswith(public_prefixes):
            return await call_next(request)

        if current_user:
            if current_user.get("role") == "user":
                required = required_feature(request.method, path)
                if required == "" or (required and not has_feature(user_features, required)):
                    return PlainTextResponse("You do not have permission to access this feature.", status_code=403)
            if current_user.get("role") == "read_only" and request.method not in {"GET", "HEAD", "OPTIONS"}:
                if path not in {"/admin-accounts/change-password"}:
                    return PlainTextResponse("Read-only accounts cannot modify OmniPBX.", status_code=403)
            return await call_next(request)

    return RedirectResponse(url=f"/login?next={path}", status_code=303)


@app.get("/")
async def root(request: Request) -> RedirectResponse:
    with psycopg.connect(settings.db_dsn, autocommit=True) as connection:
        if not is_setup_complete(connection) or not has_admin_users(connection):
            target = "/setup"
        elif principal := resolve_session(connection, request.cookies.get(AUTH_COOKIE_NAME)):
            target = (
                first_allowed_path(features_for_principal(connection, principal))
                if principal.get("role") == "user"
                else "/dashboard"
            )
        else:
            target = "/login"
    return RedirectResponse(url=target, status_code=307)


@app.get("/health")
async def health() -> dict[str, str]:
    return {
        "status": "ok",
        "database_host": settings.db_host,
        "asterisk_generated_dir": settings.generated_config_dir,
    }
