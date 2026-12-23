# 02 — Application Database Design (PostgreSQL)

Conventions: UUID primary keys (`gen_random_uuid()`), `created_at`/`updated_at` timestamptz on all tables, soft delete (`deleted_at`) only where noted, all FKs indexed, tenant tables carry `organization_id`.

## ERD

```mermaid
erDiagram
  users ||--o{ user_roles : has
  roles ||--o{ user_roles : assigned
  roles ||--o{ role_permissions : grants
  permissions ||--o{ role_permissions : in
  users ||--o{ organization_members : joins
  organizations ||--o{ organization_members : has
  roles ||--o{ organization_members : "org role"
  organizations ||--o{ organization_invitations : issues
  organizations ||--o{ workspaces : contains
  workspaces ||--o{ workspace_members : has
  users ||--o{ workspace_members : in
  users ||--o{ refresh_tokens : owns
  users ||--o{ auth_tokens : receives
  users ||--o| mfa_credentials : secures
  organizations ||--o{ database_connections : owns
  workspaces ||--o{ database_connections : groups
  database_connections ||--o{ connection_permissions : restricts
  roles ||--o{ connection_permissions : "per role"
  users ||--o{ connection_permissions : "per user"
  database_connections ||--o{ schema_snapshots : caches
  database_connections ||--o{ connection_health_checks : monitored
  users ||--o{ ai_conversations : starts
  database_connections ||--o{ ai_conversations : about
  ai_conversations ||--o{ ai_messages : contains
  users ||--o{ query_history : runs
  database_connections ||--o{ query_history : against
  ai_messages ||--o| query_history : "produced"
  organizations ||--o{ saved_query_folders : has
  saved_query_folders ||--o{ saved_queries : holds
  users ||--o{ saved_queries : authors
  saved_queries ||--o{ saved_query_shares : shared
  organizations ||--o{ dashboards : has
  dashboards ||--o{ dashboard_widgets : shows
  saved_queries ||--o{ dashboard_widgets : sources
  users ||--o{ write_confirmations : requests
  organizations ||--o{ audit_logs : records
  organizations ||--o{ security_events : flags
  subscription_plans ||--o{ subscriptions : "plan of"
  organizations ||--o{ subscriptions : has
  organizations ||--o{ usage_records : consumes
```

## Tables

### Identity & access
| Table | Purpose / key columns | Relationships & constraints |
|---|---|---|
| **users** | `email` (citext), `password_hash` (Argon2id), `full_name`, `is_active`, `email_verified_at`, `last_login_at`, `failed_login_count`, `locked_until` | UNIQUE(email). Global identity; a user can belong to many orgs |
| **roles** | `name`, `scope` (`platform`\|`organization`), `is_system` | UNIQUE(name, scope). Seeds: super_admin, org_admin, db_admin, developer, analyst, viewer |
| **permissions** | `code` (e.g. `query:execute`), `description` | UNIQUE(code) |
| **role_permissions** | `role_id`, `permission_id` | Composite PK; many-to-many |
| **user_roles** | platform-level role grants (only `super_admin`) | Composite PK(user_id, role_id); role.scope must be `platform` |
| **refresh_tokens** | `user_id`, `token_hash`, `family_id`, `expires_at`, `revoked_at`, `replaced_by`, `ip`, `user_agent` | Rotation + reuse detection by `family_id`; INDEX(user_id), UNIQUE(token_hash) |
| **auth_tokens** | `user_id`, `purpose` (`email_verify`\|`password_reset`), `token_hash`, `expires_at`, `used_at` | Single-use, short-lived, hashed |
| **mfa_credentials** | `user_id`, `secret_encrypted`, `recovery_codes_hash[]`, `enabled_at` | UNIQUE(user_id); optional MFA |

### Tenancy
| Table | Purpose | Notes |
|---|---|---|
| **organizations** | `name`, `slug`, `owner_id`, `settings` jsonb | UNIQUE(slug) |
| **organization_members** | `organization_id`, `user_id`, `role_id`, `status` | UNIQUE(organization_id, user_id); role.scope = organization. The tenant boundary |
| **organization_invitations** | `organization_id`, `email`, `role_id`, `token_hash`, `invited_by`, `expires_at`, `accepted_at` | UNIQUE(org, email) while pending |
| **workspaces** | `organization_id`, `name`, `description` | UNIQUE(org, name); groups connections/queries |
| **workspace_members** | `workspace_id`, `user_id` | Optional narrowing within an org |

### Connections
| Table | Purpose | Notes |
|---|---|---|
| **database_connections** | `organization_id`, `workspace_id`, `name`, `engine` (`postgresql`\|`mysql`), `host`, `port`, `database_name`, `username`, `password_encrypted`, `encryption_key_id`, `ssl_mode`, `allow_writes` (default false), `max_rows`, `timeout_seconds`, `status`, `last_checked_at` | UNIQUE(org, name). Password = AES-256-GCM envelope-encrypted; never returned by API |
| **connection_permissions** | `connection_id`, grantee (`role_id` or `user_id`), `allowed_schemas[]`, `allowed_tables[]`, `denied_columns[]`, `can_write` | CHECK exactly one grantee. Feeds validator allow-list and masking |
| **schema_snapshots** | `connection_id`, `schema_json` jsonb, `captured_at`, `hash` | Cached introspection for the explorer and AI prompt; avoids hitting customer DB per request |
| **connection_health_checks** | `connection_id`, `ok`, `latency_ms`, `error_code`, `checked_at` | Time-series for health monitoring; pruned by retention job |

### AI
| Table | Purpose | Notes |
|---|---|---|
| **ai_conversations** | `organization_id`, `user_id`, `connection_id`, `title` | Context for follow-ups |
| **ai_messages** | `conversation_id`, `role` (`user`\|`assistant`), `content`, `generated_sql`, `explanation`, `tables_used[]`, `model`, `input_tokens`, `output_tokens`, `validation_status` | Token counts feed usage/billing |

### Queries
| Table | Purpose | Notes |
|---|---|---|
| **query_history** | `organization_id`, `user_id`, `connection_id`, `question`, `sql_text`, `source` (`ai`\|`manual`), `status` (`success`\|`error`\|`blocked`\|`timeout`), `error_code`, `duration_ms`, `row_count`, `ai_message_id` | No result data stored. INDEX(org, user, created_at DESC); GIN trigram for search |
| **saved_query_folders** | `organization_id`, `parent_id`, `name`, `owner_id` | Self-referencing tree |
| **saved_queries** | `organization_id`, `folder_id`, `author_id`, `connection_id`, `title`, `description`, `sql_text`, `tags[]`, `visibility` (`private`\|`shared`\|`org`) | |
| **saved_query_shares** | `saved_query_id`, `user_id`, `can_edit` | UNIQUE(saved_query_id, user_id) |
| **dashboards** | `organization_id`, `owner_id`, `name` | Module 10 "save visualizations to dashboards" |
| **dashboard_widgets** | `dashboard_id`, `saved_query_id`, `chart_type`, `chart_config` jsonb, `position` jsonb | |
| **write_confirmations** | `user_id`, `connection_id`, `sql_hash`, `token_hash`, `expires_at`, `consumed_at` | Short-lived one-time token bound to exact SQL hash; implements "confirm before INSERT/UPDATE/DELETE" server-side |

### Governance & commercial
| Table | Purpose | Notes |
|---|---|---|
| **audit_logs** | `organization_id` (nullable for platform events), `actor_id`, `action`, `resource_type`, `resource_id`, `ip`, `user_agent`, `metadata` jsonb, `request_id` | Append-only (DB trigger blocks UPDATE/DELETE); partition by month |
| **security_events** | `organization_id`, `user_id`, `type` (`blocked_sql`, `login_failed`, `token_reuse`, …), `severity`, `details` jsonb | Feeds admin Security Events page |
| **subscription_plans** | `code` (free/pro/enterprise), `name`, `price_cents`, `limits` jsonb (`ai_requests_per_month`, `max_connections`, `queries_per_month`, `max_rows`, `max_members`) | Configurable limits, seeded |
| **subscriptions** | `organization_id`, `plan_id`, `status`, `current_period_start/end`, `external_customer_id`, `external_subscription_id` | One active per org (partial unique index). External ids stay null until a payment provider exists |
| **usage_records** | `organization_id`, `user_id`, `metric` (`ai_request`, `query_executed`, `ai_tokens`), `quantity`, `period_start`, `created_at` | INDEX(org, metric, period_start); aggregate for limit checks |

## Integrity & security notes
- Tenant-owned tables always include `organization_id`; composite FKs (e.g. `saved_queries(organization_id, connection_id)` → `database_connections(organization_id, id)`) prevent cross-tenant references.
- Optional hardening (Stage 9): PostgreSQL Row-Level Security keyed on `app.current_org_id` as a second isolation layer behind the repository filter.
- All schema changes via Alembic; seed data (roles, permissions, plans) in a data migration.
