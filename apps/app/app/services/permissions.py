from __future__ import annotations

import json

import psycopg
from psycopg.rows import dict_row


ALL_FEATURES = {
    "admin_accounts:manage", "admin_accounts:view",
    "api_push:manage", "api_push:send_test", "api_push:view",
    "crm_integration:manage", "crm_integration:view",
    "audit_log:view",
    "backup_restore:backup", "backup_restore:restore", "backup_restore:view",
    "call_logs:export", "call_logs:recordings", "call_logs:view", "call_logs:view_own",
    "call_records:download", "call_records:view",
    "call_routing:manage", "call_routing:view",
    "callbacks:complete", "callbacks:take", "callbacks:view",
    "dashboard:view",
    "data_scope:all", "data_scope:group", "data_scope:own",
    "groups:manage", "groups:view",
    "inbound_routes:manage", "inbound_routes:view",
    "ivrs:manage", "ivrs:view",
    "live_overview:supervise", "live_overview:view",
    "permissions:manage", "permissions:view",
    "queues:manage", "queues:view",
    "reports:export", "reports:view",
    "ring_groups:manage", "ring_groups:view",
    "settings:manage", "settings:view",
    "softphone:configure", "softphone:provision", "softphone:view",
    "status:run_checks", "status:view",
    "trunks:manage", "trunks:test", "trunks:view",
    "users:create", "users:delete", "users:edit", "users:view",
    "voicemail:delete", "voicemail:manage", "voicemail:view",
    "working_hours:manage", "working_hours:view",
}

BUILTIN_PERMISSION_FEATURES = {
    "User": {
        "dashboard:view",
        "data_scope:own",
        "call_logs:view_own",
        "live_overview:view",
        "softphone:view",
    },
    "Supervisor": {
        "dashboard:view",
        "data_scope:group",
        "live_overview:view",
        "live_overview:supervise",
        "users:view",
        "call_logs:view",
        "callbacks:view",
        "callbacks:take",
        "callbacks:complete",
        "call_records:view",
        "reports:view",
        "softphone:view",
    },
    "Admin": ALL_FEATURES,
}

NAV_FEATURES = {
    "/dashboard": "dashboard:view",
    "/live-overview": "live_overview:view",
    "/extensions": "users:view",
    "/trunks": "trunks:view",
    "/call-routing": "call_routing:view",
    "/call-routing/auto-dialer/leads": "call_routing:view",
    "/call-logs": "call_logs:view_own",
    "/callbacks": "callbacks:view",
    "/call-records": "call_records:view",
    "/welcome-messages": "voicemail:view",
    "/reports": "reports:view",
    "/settings": "settings:view",
    "/network": "status:view",
    "/call-quality": "reports:view",
    "/status": "status:view",
    "/erp-integration": "crm_integration:view",
    "/softphone": "softphone:configure",
    "/admin-accounts": "admin_accounts:view",
    "/backup-restore": "backup_restore:view",
}


def features_for_principal(connection: psycopg.Connection, principal: dict | None) -> set[str]:
    if not principal:
        return set()
    if principal.get("role") != "user":
        return set(ALL_FEATURES)

    extension = str(principal.get("extension") or principal.get("username") or "").strip()
    if not extension:
        return set()
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """
            SELECT
                COALESCE(permission.name, group_permission.name, 'User') AS permission_name,
                COALESCE(permission.features, group_permission.features, '[]'::jsonb) AS features
            FROM extensions extension_row
            LEFT JOIN user_profiles profile ON profile.extension = extension_row.extension
            LEFT JOIN user_permissions permission ON permission.id = profile.permission_id
            LEFT JOIN user_groups group_row ON group_row.id = profile.group_id
            LEFT JOIN user_permissions group_permission ON group_permission.id = group_row.permission_id
            WHERE extension_row.extension = %(extension)s
            """,
            {"extension": extension},
        )
        row = cursor.fetchone()
    if not row:
        return set()
    features = _normalize_features(row.get("features"))
    if any(":" in feature for feature in features):
        return {feature for feature in features if feature in ALL_FEATURES}
    permission_name = str(row.get("permission_name") or "User")
    return set(BUILTIN_PERMISSION_FEATURES.get(permission_name, set()))


def has_feature(features: set[str], required: str) -> bool:
    if required == "call_logs:view_own" and "call_logs:view" in features:
        return True
    if required == "crm_integration:view" and "api_push:view" in features:
        return True
    if required == "crm_integration:manage" and "api_push:manage" in features:
        return True
    return required in features


def allowed_extensions_for_principal(
    connection: psycopg.Connection,
    principal: dict | None,
    user_features: set[str] | None = None,
) -> set[str] | None:
    """Return allowed extension set for data isolation, or None for unrestricted access."""
    if not principal:
        return set()
    role = str(principal.get("role") or "")
    if role != "user":
        return None
    features = user_features if user_features is not None else features_for_principal(connection, principal)
    if "data_scope:all" in features:
        return None
    extension = str(principal.get("extension") or principal.get("username") or "").strip()
    if not extension:
        return set()
    if "data_scope:group" in features:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT DISTINCT peer.extension
                FROM user_profiles me
                JOIN user_profiles peer ON peer.group_id = me.group_id
                WHERE me.extension = %s
                  AND me.group_id IS NOT NULL
                """,
                (extension,),
            )
            members = {str(row[0]).strip() for row in cursor.fetchall() if row[0]}
        members.add(extension)
        return members
    return {extension}


def group_names_by_extension(connection: psycopg.Connection) -> dict[str, str]:
    """Map each extension to its assigned department/group name."""
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT profile.extension, group_row.name
            FROM user_profiles profile
            JOIN user_groups group_row ON group_row.id = profile.group_id
            """
        )
        return {str(row[0]).strip(): str(row[1]).strip() for row in cursor.fetchall() if row[0] and row[1]}


def filter_overview_by_extensions(
    overview: dict[str, object],
    allowed_exts: set[str] | None,
) -> dict[str, object]:
    """Filter a live overview snapshot so users only see their allowed group/own calls."""
    if allowed_exts is None:
        return overview
    raw_calls = list(overview.get("active_calls") or [])
    raw_users = list(overview.get("active_users") or [])
    calls = []
    for call in raw_calls:
        c_from = str(call.get("from") or "").strip()
        c_to = str(call.get("to") or "").strip()
        c_id = str(call.get("id") or "")
        ch_ext = c_id.split("/", 1)[1].split("-", 1)[0] if c_id.startswith("PJSIP/") else ""
        if c_from in allowed_exts or c_to in allowed_exts or ch_ext in allowed_exts:
            calls.append(call)
    users = [u for u in raw_users if str(u.get("extension") or "").strip() in allowed_exts]
    summary = dict(overview.get("summary") or {})
    summary["active_calls"] = len(calls)
    summary["active_users"] = len([u for u in users if u.get("status") in {"Online", "On Call"}])
    return {
        **overview,
        "summary": summary,
        "active_calls": calls,
        "active_users": users,
    }


def filter_navigation(nav_sections: list[dict], features: set[str]) -> list[dict]:
    filtered: list[dict] = []
    for section in nav_sections:
        items = [
            dict(item)
            for item in section["items"]
            if has_feature(features, NAV_FEATURES.get(item["href"]) or "")
        ]
        if items:
            filtered.append({**section, "items": items})
    return filtered


def first_allowed_path(features: set[str]) -> str:
    for path, feature in NAV_FEATURES.items():
        if has_feature(features, feature):
            return path
    if "softphone:view" in features:
        return "/softphone"
    return "/my-profile"


def required_feature(method: str, path: str) -> str | None:
    method = method.upper()
    write = method not in {"GET", "HEAD", "OPTIONS"}

    if path in {"/", "/logout"} or path.startswith("/my-profile") or path.startswith("/user-photos"):
        return None
    if path.startswith("/dashboard"):
        return "dashboard:view"
    if path.startswith("/live-overview/supervisor-action"):
        return "live_overview:supervise"
    if path.startswith("/live-overview"):
        return "live_overview:view"
    if path.startswith("/api/extensions"):
        return "users:view" if not write else ("users:delete" if method == "DELETE" else "users:create")
    if path.startswith("/extensions/permissions"):
        return "permissions:manage" if write else "permissions:view"
    if path.startswith("/extensions/groups"):
        return "groups:manage" if write else "groups:view"
    if path.startswith("/extensions"):
        if not write:
            return "users:view"
        if path.endswith("/delete"):
            return "users:delete"
        if path.endswith("/create"):
            return "users:create"
        return "users:edit"
    if path.startswith("/api/trunks") or path.startswith("/trunks"):
        if not write:
            return "trunks:view"
        return "trunks:test" if path.endswith("/test") or path == "/trunks/test" else "trunks:manage"
    if path.startswith("/call-routing"):
        return "call_routing:manage" if write else "call_routing:view"
    if path.startswith("/api/inbound-routes") or path.startswith("/inbound-routes"):
        return "inbound_routes:manage" if write else "inbound_routes:view"
    if path.startswith("/api/ring-groups") or path.startswith("/ring-groups"):
        return "ring_groups:manage" if write else "ring_groups:view"
    if path.startswith("/api/queues") or path.startswith("/queues"):
        return "queues:manage" if write else "queues:view"
    if path.startswith("/api/ivrs") or path.startswith("/ivrs"):
        return "ivrs:manage" if write else "ivrs:view"
    if path.startswith("/api/working-hours") or path.startswith("/working-hours"):
        return "working_hours:manage" if write else "working_hours:view"
    if path.startswith("/api/call-recordings"):
        return "call_logs:recordings"
    if path.startswith("/api/call-logs") or path.startswith("/call-logs"):
        if path.endswith("/export"):
            return "call_logs:export"
        return "call_logs:view_own"
    if path.startswith("/api/callbacks") or path.startswith("/callbacks"):
        if path.endswith("/take"):
            return "callbacks:take"
        if path.endswith("/done"):
            return "callbacks:complete"
        return "callbacks:view"
    if path.startswith("/call-records"):
        return "call_records:download" if "download" in path else "call_records:view"
    if path.startswith("/voicemail/messages"):
        return "voicemail:delete" if write else "voicemail:view"
    if path.startswith("/api/welcome-messages") or path.startswith(("/welcome-messages", "/welcome-greeting")):
        return "voicemail:manage" if write else "voicemail:view"
    if path.startswith("/reports/export"):
        return "reports:export"
    if path.startswith("/reports"):
        return "reports:view"
    if path.startswith("/audit-log"):
        return "audit_log:view"
    if path.startswith("/settings"):
        return "settings:manage" if write else "settings:view"
    if path.startswith("/status/usage"):
        return "dashboard:view"
    if path.startswith("/status"):
        return "status:run_checks" if write else "status:view"
    if path.startswith("/backup-restore"):
        if not write:
            return "backup_restore:view"
        return "backup_restore:restore" if path.endswith("/restore") else "backup_restore:backup"
    if path.startswith("/erp-integration"):
        return "crm_integration:manage" if write else "crm_integration:view"
    if path.startswith("/admin-accounts"):
        return "admin_accounts:manage" if write else "admin_accounts:view"
    if path == "/api/softphone/bootstrap":
        return "softphone:configure"
    if path == "/softphone":
        return "softphone:configure"
    if path.startswith("/api/softphone/settings") or path.startswith("/softphone/settings"):
        return "softphone:configure"
    if path.startswith("/softphone/extension/download"):
        return "softphone:provision"
    if path.startswith("/softphone/desktop/"):
        return "softphone:provision"
    if path == "/setup/internal-ca.crt":
        return "softphone:provision"
    if path == "/api/softphone/desktop/current":
        return "softphone:provision"
    if path.startswith("/api/softphone") or path.startswith("/softphone") or path.startswith("/webphone"):
        return "softphone:view"
    if path.startswith("/api/system/update"):
        return "settings:manage" if write else "settings:view"
    if path.startswith("/api/system"):
        return "status:run_checks" if write else "status:view"
    return ""


def _normalize_features(value) -> list[str]:
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return []
        if isinstance(parsed, list):
            return [str(item).strip() for item in parsed if str(item).strip()]
    return []
