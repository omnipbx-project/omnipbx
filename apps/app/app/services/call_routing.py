import json

import psycopg
from psycopg.rows import dict_row


LIST_RULES_SQL = """
SELECT id, section_slug, item_slug, name, enabled, config_json
FROM call_routing_rules
ORDER BY section_slug, item_slug, name;
"""

LIST_RULES_FOR_ITEM_SQL = """
SELECT id, section_slug, item_slug, name, enabled, config_json
FROM call_routing_rules
WHERE section_slug = %(section_slug)s
  AND item_slug = %(item_slug)s
ORDER BY name;
"""

UPSERT_RULE_SQL = """
INSERT INTO call_routing_rules (section_slug, item_slug, name, enabled, config_json)
VALUES (%(section_slug)s, %(item_slug)s, %(name)s, %(enabled)s, %(config_json)s::jsonb)
ON CONFLICT (section_slug, item_slug, name) DO UPDATE
SET enabled = EXCLUDED.enabled,
    config_json = EXCLUDED.config_json,
    updated_at = NOW()
RETURNING id, section_slug, item_slug, name, enabled, config_json;
"""

DELETE_RULE_SQL = """
DELETE FROM call_routing_rules
WHERE id = %(rule_id)s
RETURNING id;
"""


def list_call_routing_rules(connection: psycopg.Connection) -> list[dict]:
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(LIST_RULES_SQL)
        return [_normalize_rule(row) for row in cursor.fetchall()]


def list_call_routing_item_rules(
    connection: psycopg.Connection,
    section_slug: str,
    item_slug: str,
) -> list[dict]:
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            LIST_RULES_FOR_ITEM_SQL,
            {"section_slug": section_slug, "item_slug": item_slug},
        )
        return [_normalize_rule(row) for row in cursor.fetchall()]


def save_call_routing_rule(
    connection: psycopg.Connection,
    *,
    section_slug: str,
    item_slug: str,
    name: str,
    enabled: bool,
    config: dict[str, str],
) -> dict:
    values = {
        "section_slug": section_slug,
        "item_slug": item_slug,
        "name": name.strip(),
        "enabled": enabled,
        "config_json": json.dumps({key: value.strip() for key, value in config.items()}),
    }
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(UPSERT_RULE_SQL, values)
        return _normalize_rule(cursor.fetchone())


def delete_call_routing_rule(connection: psycopg.Connection, rule_id: int) -> bool:
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(DELETE_RULE_SQL, {"rule_id": rule_id})
        return bool(cursor.fetchone())


def rules_by_item(rules: list[dict]) -> dict[tuple[str, str], list[dict]]:
    grouped: dict[tuple[str, str], list[dict]] = {}
    for rule in rules:
        grouped.setdefault((rule["section_slug"], rule["item_slug"]), []).append(rule)
    return grouped


def _normalize_rule(row: dict) -> dict:
    rule = dict(row)
    config = rule.get("config_json") or {}
    if isinstance(config, str):
        try:
            config = json.loads(config)
        except json.JSONDecodeError:
            config = {}
    rule["config"] = config
    return rule


def _split_csv(value: object) -> list[str]:
    return [part.strip() for part in str(value or "").split(",") if part.strip()]


def _extensions_by_group(profiles_by_ext: dict[str, dict]) -> dict[str, list[str]]:
    grouped: dict[str, list[str]] = {}
    for ext, profile in sorted(profiles_by_ext.items()):
        group_name = str(profile.get("group_name") or "").strip()
        if group_name:
            grouped.setdefault(group_name, []).append(str(ext))
    return grouped


def _expand_route_sources(
    source_type: str,
    source_values: list[str],
    extensions_by_group: dict[str, list[str]],
) -> dict[str, str]:
    """Return mapping of extension -> origin label ('direct' or \"group 'name'\")."""
    resolved: dict[str, str] = {}
    if source_type == "group":
        for group_name in source_values:
            for ext in extensions_by_group.get(group_name, []):
                resolved.setdefault(ext, f"group '{group_name}'")
    elif source_type == "user":
        for ext in source_values:
            resolved.setdefault(ext, "direct")
    return resolved


def find_outbound_route_conflicts(
    existing_rules: list[dict],
    profiles_by_ext: dict[str, dict],
    *,
    source_type: str,
    source_values: str | list[str],
    exclude_rule_name: str = "",
    exclude_rule_id: int | None = None,
) -> list[str]:
    """Enforce strict 1 extension = 1 enabled outbound route across all dial patterns."""
    values = _split_csv(source_values) if isinstance(source_values, str) else [str(v).strip() for v in source_values if str(v).strip()]
    ext_by_group = _extensions_by_group(profiles_by_ext)
    candidate_exts = _expand_route_sources(source_type, values, ext_by_group)
    if not candidate_exts:
        return []

    conflicts: list[str] = []
    seen_exts: set[str] = set()
    excluded_name = exclude_rule_name.strip().lower()

    for rule in existing_rules:
        if not rule.get("enabled"):
            continue
        if rule.get("section_slug") not in (None, "outgoing-calls"):
            continue
        if rule.get("item_slug") not in (None, "routes"):
            continue
        if exclude_rule_id is not None and rule.get("id") is not None and int(rule["id"]) == int(exclude_rule_id):
            continue
        rule_name = str(rule.get("name") or "").strip()
        if excluded_name and rule_name.lower() == excluded_name:
            continue

        cfg = rule.get("config") or rule.get("config_json") or {}
        if isinstance(cfg, str):
            try:
                cfg = json.loads(cfg)
            except json.JSONDecodeError:
                cfg = {}
        existing_type = str(cfg.get("source_type") or "").strip()
        existing_values = _split_csv(cfg.get("source_values"))
        existing_trunk = str(cfg.get("trunk") or "").strip() or "unknown"
        existing_exts = _expand_route_sources(existing_type, existing_values, ext_by_group)

        for ext, candidate_origin in candidate_exts.items():
            if ext in seen_exts or ext not in existing_exts:
                continue
            seen_exts.add(ext)
            existing_origin = existing_exts[ext]
            if existing_origin == "direct":
                where = f"directly in Outbound Route '{rule_name}' (trunk: {existing_trunk})"
            else:
                where = f"in Outbound Route '{rule_name}' (trunk: {existing_trunk}) via {existing_origin}"
            if candidate_origin == "direct":
                conflicts.append(f"Extension {ext} is already assigned {where}.")
            else:
                conflicts.append(f"Cannot add {candidate_origin}: extension {ext} is already assigned {where}.")

        if source_type == "group" and existing_type == "group":
            for group_name in values:
                if group_name in existing_values and not any(f"group '{group_name}'" in msg for msg in conflicts):
                    conflicts.append(
                        f"Group '{group_name}' is already assigned to Outbound Route '{rule_name}' (trunk: {existing_trunk})."
                    )
    return conflicts


def build_outbound_assignment_map(
    existing_rules: list[dict],
    profiles_by_ext: dict[str, dict],
    *,
    exclude_rule_id: int | None = None,
) -> dict[str, dict[str, str]]:
    """Return UI badge labels for extensions and groups already used by other enabled outbound routes."""
    ext_by_group = _extensions_by_group(profiles_by_ext)
    ext_labels: dict[str, str] = {}
    group_labels: dict[str, str] = {}

    for rule in existing_rules:
        if not rule.get("enabled"):
            continue
        if exclude_rule_id is not None and rule.get("id") is not None and int(rule["id"]) == int(exclude_rule_id):
            continue
        cfg = rule.get("config") or rule.get("config_json") or {}
        if isinstance(cfg, str):
            try:
                cfg = json.loads(cfg)
            except json.JSONDecodeError:
                cfg = {}
        rule_name = str(rule.get("name") or "").strip()
        trunk = str(cfg.get("trunk") or "").strip()
        suffix = f" ({trunk})" if trunk else ""
        src_type = str(cfg.get("source_type") or "").strip()
        src_values = _split_csv(cfg.get("source_values"))

        if src_type == "group":
            for gname in src_values:
                group_labels.setdefault(gname, f"Used in: {rule_name}{suffix}")
                for ext in ext_by_group.get(gname, []):
                    ext_labels.setdefault(ext, f"Used in: {rule_name} via group '{gname}'{suffix}")
        elif src_type == "user":
            for ext in src_values:
                ext_labels.setdefault(ext, f"Used in: {rule_name}{suffix}")
                gname = str((profiles_by_ext.get(ext) or {}).get("group_name") or "").strip()
                if gname:
                    group_labels.setdefault(gname, f"Has ext {ext} in: {rule_name}{suffix}")

    return {"extensions": ext_labels, "groups": group_labels}


def validate_outbound_route_assignment(
    connection: psycopg.Connection,
    *,
    name: str,
    enabled: bool,
    config: dict[str, str],
) -> None:
    if not enabled:
        return
    from app.services.user_management import profiles_by_extension

    existing_rules = list_call_routing_item_rules(connection, "outgoing-calls", "routes")
    profiles = profiles_by_extension(connection)
    conflicts = find_outbound_route_conflicts(
        existing_rules,
        profiles,
        source_type=str(config.get("source_type") or "").strip(),
        source_values=str(config.get("source_values") or ""),
        exclude_rule_name=name,
    )
    if conflicts:
        raise ValueError(" ".join(conflicts))


def validate_user_group_for_outbound_routes(
    connection: psycopg.Connection,
    *,
    extension: str,
    new_group_name: str,
) -> None:
    target_group = new_group_name.strip()
    if not target_group:
        return
    rules = list_call_routing_item_rules(connection, "outgoing-calls", "routes")
    matching_direct: list[dict] = []
    matching_group: list[dict] = []
    for rule in rules:
        if not rule.get("enabled"):
            continue
        cfg = rule.get("config") or {}
        src_type = str(cfg.get("source_type") or "").strip()
        src_values = _split_csv(cfg.get("source_values"))
        if src_type == "user" and extension in src_values:
            matching_direct.append(rule)
        elif src_type == "group" and target_group in src_values:
            matching_group.append(rule)

    if matching_group and matching_direct:
        direct_rule = matching_direct[0]
        group_rule = matching_group[0]
        raise ValueError(
            f"Cannot move extension {extension} to group '{target_group}' "
            f"(used by Outbound Route '{group_rule['name']}') because extension {extension} "
            f"is already assigned directly to Outbound Route '{direct_rule['name']}'."
        )
    if len(matching_group) > 1:
        names = ", ".join(f"'{r['name']}'" for r in matching_group)
        raise ValueError(
            f"Cannot move extension {extension} to group '{target_group}' "
            f"because that group is assigned to multiple outbound routes: {names}."
        )


def find_trunk_outbound_route_references(
    connection: psycopg.Connection,
    trunk_name: str,
) -> list[str]:
    target = trunk_name.strip()
    if not target:
        return []
    rules = list_call_routing_item_rules(connection, "outgoing-calls", "routes")
    return [
        str(rule["name"])
        for rule in rules
        if rule.get("enabled") and str((rule.get("config") or {}).get("trunk") or "").strip() == target
    ]


def find_outbound_health_warnings(
    rules: list[dict],
    trunks: list[dict],
    profiles_by_ext: dict[str, dict],
) -> list[str]:
    warnings: list[str] = []
    enabled_trunks = {str(t["name"]) for t in trunks if t.get("enabled")}
    ext_by_group = _extensions_by_group(profiles_by_ext)
    owner_by_ext: dict[str, tuple[str, str, str]] = {}

    for rule in rules:
        if not rule.get("enabled"):
            continue
        rule_name = str(rule.get("name") or "").strip()
        cfg = rule.get("config") or {}
        trunk = str(cfg.get("trunk") or "").strip()
        if trunk and trunk not in enabled_trunks:
            warnings.append(f"Outbound Route '{rule_name}' points to missing or disabled trunk '{trunk}'.")
        src_type = str(cfg.get("source_type") or "").strip()
        src_values = _split_csv(cfg.get("source_values"))
        for ext, origin in _expand_route_sources(src_type, src_values, ext_by_group).items():
            if ext in owner_by_ext:
                prev_route, prev_trunk, prev_origin = owner_by_ext[ext]
                warnings.append(
                    f"Conflict: Extension {ext} is in both '{prev_route}' ({prev_trunk}, {prev_origin}) and '{rule_name}' ({trunk}, {origin})."
                )
            else:
                owner_by_ext[ext] = (rule_name, trunk, origin)
    return warnings
