"""Static role -> permission catalogue. Seeded into the DB by migration; the DB is the runtime source of truth."""

PERMISSIONS: dict[str, str] = {
    "org:read": "View organization", "org:update": "Update organization settings",
    "member:read": "View members", "member:invite": "Invite members", "member:manage": "Change roles / remove members",
    "connection:read": "View connections", "connection:create": "Create connections",
    "connection:update": "Edit connections", "connection:delete": "Delete connections",
    "schema:read": "Browse schemas",
    "ai:generate": "Use AI SQL assistant",
    "query:execute": "Execute read queries", "query:write": "Execute write queries (with confirmation)",
    "history:read": "View own query history", "history:read_all": "View organization query history",
    "saved_query:read": "View saved queries", "saved_query:write": "Create/edit saved queries",
    "dashboard:read": "View dashboards", "dashboard:write": "Create/edit dashboards",
    "analytics:read": "View analytics", "billing:manage": "Manage subscription",
    "audit:read": "View audit logs and security events",
    "admin:platform": "Platform administration",
}

_ALL_ORG = {p for p in PERMISSIONS if p != "admin:platform"}
_READ = {"org:read", "member:read", "connection:read", "schema:read", "history:read", "saved_query:read",
         "dashboard:read", "analytics:read"}

ROLE_PERMISSIONS: dict[tuple[str, str], set[str]] = {
    ("super_admin", "platform"): set(PERMISSIONS),
    ("org_admin", "organization"): _ALL_ORG,
    ("db_admin", "organization"): _READ | {"connection:create", "connection:update", "connection:delete", "ai:generate",
                                           "query:execute", "query:write", "saved_query:write", "dashboard:write",
                                           "history:read_all"},
    ("developer", "organization"): _READ | {"ai:generate", "query:execute", "saved_query:write", "dashboard:write"},
    ("analyst", "organization"): _READ | {"ai:generate", "query:execute", "saved_query:write", "dashboard:write"},
    ("viewer", "organization"): _READ,
}
