from fastapi import Request
from starlette.templating import Jinja2Templates

from app.core.settings import get_settings
from app.services.permissions import filter_navigation
from app.services.updates import get_update_banner


templates = Jinja2Templates(directory="app/templates")

NAV_SECTIONS = [
    {"title": "Home", "items": [
        {"href": "/dashboard", "label": "Dashboard", "icon": "▦"},
        {"href": "/live-overview", "label": "Live Overview", "icon": "◉"},
    ]},
    {"title": "Calls", "items": [
        {"href": "/call-logs", "label": "Call Log", "icon": "☏"},
        {"href": "/callbacks", "label": "Follow Up", "icon": "◎"},
        {"href": "/call-records", "label": "Call Records", "icon": "◌"},
        {"href": "/call-routing/auto-dialer/leads", "label": "Leads", "icon": "☷"},
    ]},
    {"title": "Phone setup", "items": [
        {"href": "/call-routing", "label": "Call Routing", "icon": "↗"},
        {"href": "/extensions", "label": "Users", "icon": "◫"},
        {"href": "/trunks", "label": "Trunks", "icon": "⌁"},
        {"href": "/welcome-messages", "label": "Voicemail", "icon": "✉"},
        {"href": "/softphone", "label": "Softphone", "icon": "☎"},
    ]},
    {"title": "Reports", "items": [
        {"href": "/reports", "label": "Reports", "icon": "▣"},
        {"href": "/call-quality", "label": "Call Quality", "icon": "◈"},
    ]},
    {"title": "System", "items": [
        {"href": "/settings", "label": "Settings", "icon": "⚙"},
        {"href": "/network", "label": "Network", "icon": "⇄"},
        {"href": "/admin-accounts", "label": "Admin Accounts", "icon": "♙"},
        {"href": "/backup-restore", "label": "Backup & Restore", "icon": "⟲"},
        {"href": "/erp-integration", "label": "CRM / ERP API", "icon": "⇄"},
        {"href": "/status", "label": "Advanced", "icon": "◇"},
    ]},
]

_ROUTING = ("Call Routing", "/call-routing")
_INCOMING = ("Incoming Calls", "/call-routing/incoming-calls")
_SECTIONS = {"incoming-calls": "Incoming Calls", "outgoing-calls": "Outgoing Calls", "internal-calls": "Internal Calls"}
_INCOMING_PAGES = ("/inbound-routes", "/welcome-greeting", "/working-hours", "/ivrs", "/queues")


def back_link(path: str):
    """One place that decides where the Back button goes: always the parent page."""
    path = path.rstrip("/")
    if path in _INCOMING_PAGES or path == "/welcome-messages":
        return _INCOMING
    if path.startswith("/call-routing/auto-dialer/campaigns/"):
        return ("Campaigns", "/call-routing/auto-dialer/campaigns")
    if path.startswith("/call-routing/auto-dialer/"):
        return _ROUTING
    parts = path.strip("/").split("/")
    if parts[0] != "call-routing" or len(parts) < 2:
        return None
    if len(parts) == 2 or parts[1] not in _SECTIONS:
        return _ROUTING
    return (_SECTIONS[parts[1]], f"/call-routing/{parts[1]}")


def render_template(
    request: Request,
    template_name: str,
    *,
    page_title: str,
    page_description: str,
    active_nav: str,
    **context,
):
    settings = get_settings()
    current_user = getattr(request.state, "current_user", None)
    user_features = set(getattr(request.state, "user_features", set()))
    search_by_nav = {
        "/dashboard": {
            "placeholder": "Search user, extension, call...",
            "label": "Search user, extension, call",
        },
        "/live-overview": {
            "placeholder": "Search call, user, trunk...",
            "label": "Search call, user, trunk",
        },
        "/extensions": {
            "placeholder": "Search user or extension...",
            "label": "Search user or extension",
        },
        "/trunks": {
            "placeholder": "Search trunk or provider...",
            "label": "Search trunk or provider",
        },
        "/call-routing": {
            "placeholder": "Search routing option...",
            "label": "Search routing option",
        },
        "/call-routing/auto-dialer/leads": {
            "placeholder": "Search lead or number...",
            "label": "Search leads",
        },
        "/call-logs": {
            "placeholder": "Search caller, number...",
            "label": "Search call log",
        },
        "/callbacks": {
            "placeholder": "Search customer...",
            "label": "Search follow up",
        },
        "/call-records": {
            "placeholder": "Search recording...",
            "label": "Search call records",
        },
        "/welcome-messages": {
            "placeholder": "Search voicemail...",
            "label": "Search voicemail",
        },
        "/audit-log": {
            "placeholder": "Search report...",
            "label": "Search reports",
        },
        "/reports": {
            "placeholder": "Search report...",
            "label": "Search reports",
        },
        "/settings": {
            "placeholder": "Search settings...",
            "label": "Search settings",
        },
        "/status": {
            "placeholder": "Search status...",
            "label": "Search status",
        },
        "/erp-integration": {
            "placeholder": "Search CRM / ERP clients...",
            "label": "Search CRM / ERP clients",
        },
    }
    topbar_search = context.pop(
        "topbar_search",
        search_by_nav.get(
            active_nav,
            {
                "placeholder": "Search this page...",
                "label": "Search this page",
            },
        ),
    )
    show_shell = context.pop("show_shell", True)
    show_header_controls = bool(show_shell and current_user)
    show_notifications = context.pop("show_notifications", show_header_controls)
    show_profile_avatar = context.pop("show_profile_avatar", show_header_controls)
    topbar_action = context.pop("topbar_action", None)
    base_context = {
        "request": request,
        "app_name": settings.app_name,
        "app_version": settings.app_version,
        "page_title": page_title,
        "page_description": page_description,
        "active_nav": "/call-routing" if active_nav in _INCOMING_PAGES else active_nav,
        "back_link": back_link(request.url.path),
        "nav_sections": filter_navigation(NAV_SECTIONS, user_features) if current_user and current_user.get("role") == "user" else NAV_SECTIONS,
        "show_shell": show_shell,
        "current_user": current_user,
        "user_features": user_features,
        "update_banner": get_update_banner(settings),
        "topbar_search": topbar_search,
        "show_notifications": show_notifications,
        "show_profile_avatar": show_profile_avatar,
        "topbar_action": topbar_action,
        "page_css": context.pop("page_css", []),
        "page_js": context.pop("page_js", []),
    }
    base_context.update(context)
    return templates.TemplateResponse(template_name, base_context)
