# 01 — Requirements Analysis & System Architecture

## 1. Requirements analysis (summary)

**Product:** multi-tenant SaaS. Users connect their own PostgreSQL/MySQL databases, ask questions in English, and receive validated SQL, results, explanations and charts.

**Core capabilities:** auth/RBAC, organizations (tenants), connection management, schema explorer, AI NL→SQL, Monaco editor, validation + execution engine, results grid, explanations, charts/dashboards, history, saved queries, admin/monitoring, plans & usage limits.

**Key architectural drivers**

| Driver | Consequence |
|---|---|
| We execute SQL on *customers'* databases | Execution engine is the highest-risk component; defense-in-depth (parser + DB-level read-only + timeouts) |
| LLM output is untrusted | AI never touches a DB; its SQL goes through the same validator as manual SQL |
| Multi-tenant | `organization_id` on every tenant-owned row; enforced in repository layer + tested |
| Credentials for external DBs | Encrypted at rest (envelope encryption), decrypted only in the execution service, never serialized to API responses/logs |
| Strict 3 layers | Frontend ↛ external DB; API routes ↛ SQL/ORM; services ↛ HTTP/SQLAlchemy details |

### Assumptions / decisions needing your confirmation (see end of doc)
Listed in section 8.

## 2. Three-layer architecture

```
┌──────────────────────────────────────────────────────────────────────────────┐
│ LAYER 1 — PRESENTATION  (React + TS + Vite + Tailwind + shadcn/ui)           │
│  Pages ─ Feature modules ─ UI components ─ TanStack Query hooks ─ API client │
│  Monaco · Recharts · React Router · Zod form validation                      │
│  Responsibilities: render, navigate, validate forms, call REST API           │
│  FORBIDDEN: DB drivers, secrets, business rules, authorization decisions     │
└──────────────────────────────────┬───────────────────────────────────────────┘
                                   │  HTTPS · JSON · Bearer JWT (access) + httpOnly refresh cookie
┌──────────────────────────────────▼───────────────────────────────────────────┐
│ LAYER 2 — BUSINESS LOGIC  (FastAPI)                                          │
│                                                                              │
│  api/ (routers, deps, middleware)   ← HTTP only: parse, authN, call service  │
│     │                                                                        │
│  services/ ← all business rules, orchestration, authorization, transactions  │
│     ├─ AuthService, OrgService, MembershipService, RBAC/PolicyService        │
│     ├─ ConnectionService  → ExternalDBGateway (pools, drivers)               │
│     ├─ SchemaService      (introspect + cache + relevance selection)         │
│     ├─ AIService          → LLMClient(Claude) + PromptBuilder + SQLExtractor │
│     ├─ SQLValidationService (SQLGlot AST policy engine)                      │
│     ├─ QueryExecutionService (limits, timeout, masking, audit)               │
│     ├─ HistoryService, SavedQueryService, VisualizationService               │
│     └─ AuditService, UsageService, SubscriptionService (BillingProvider port)│
│     │                                                                        │
│  repositories/ ← only layer that issues SQL to the *application* DB          │
│  core/ (config, security, crypto, errors, logging, rate limit)               │
└───────────────┬───────────────────────────────────────┬──────────────────────┘
                │ SQLAlchemy 2.x (async) / Alembic      │ read-only drivers (asyncpg / aiomysql)
┌───────────────▼──────────────────────┐   ┌────────────▼──────────────────────┐
│ LAYER 3 — DATA                       │   │ EXTERNAL CUSTOMER DATABASES       │
│ Application PostgreSQL               │   │ PostgreSQL / MySQL                │
│ users, orgs, RBAC, connections       │   │ accessed ONLY by                  │
│ (encrypted creds), history, audit,   │   │ ExternalDBGateway, with a         │
│ usage, subscriptions                 │   │ least-privilege read-only user    │
└──────────────────────────────────────┘   └───────────────────────────────────┘
        Side systems: Anthropic API (from AIService only) · SMTP (email) · Azure Key Vault (secrets/KEK) · Redis (rate limit, optional cache)
```

**Dependency rule:** `api → services → repositories → models`. `schemas` (Pydantic) are the contract at the API edge; services use domain DTOs/ORM models. Nothing imports upward.

### Layer-boundary enforcement
- Backend: `import-linter` contract in CI (api may not import repositories/models directly; services may not import fastapi).
- Frontend: ESLint `no-restricted-imports` (pages may not import `axios`/fetch directly; only `api/` modules do).

## 3. Core flow: question → results

```
User question ─► POST /ai/generate-sql
  1 AuthN (JWT) → 2 AuthZ (permission ai:generate, connection access) → 3 usage limit check
  4 SchemaService: load cached schema → select relevant tables (keyword/embedding-free scoring + FK expansion)
  5 PromptBuilder: system prompt + relevant schema + conversation context (no row data)
  6 LLMClient(Claude) → SQL + short rationale
  7 SQLValidationService (same pipeline as manual) → verdict attached
  8 Persist ai_messages; record usage; audit
◄─ { sql, explanation, validation, tables_used }

User clicks Execute ─► POST /queries/execute  (SQL is re-validated; client-supplied "validated" flags are ignored)
```

### Execution pipeline (Module 7)
1. Receive SQL + connection_id
2. Authorize: org membership, role permission (`query:execute` / `query:write`), `connection_permissions`
3. SQLGlot parse (dialect from connection) → syntax errors returned
4. Single statement only (reject `;`-chained)
5. AST policy: allow `SELECT` (incl. CTE, subqueries, set ops); deny DDL/DCL/admin; DML only if role + connection allow it **and** a confirmation token is supplied; block dangerous functions (`pg_sleep`, `pg_read_file`, `lo_import`, `dblink`, `COPY`, `LOAD_FILE`, `INTO OUTFILE`, `SET`, …)
6. Table allow-list check against `connection_permissions` (schema/table/column deny-list)
7. Apply/lower `LIMIT` (AST rewrite) to plan max rows
8. Execute in a **read-only transaction** (`SET TRANSACTION READ ONLY`, `statement_timeout` / `MAX_EXECUTION_TIME`), pooled connection, fetch with hard row/byte cap
9. Mask columns per policy; return structured result
10. Write `query_history` + `audit_logs` + `usage_records`

Defense in depth: even if the parser were bypassed, the DB user is read-only (documented as a connection prerequisite; connection test warns if the user has write privileges) and the transaction is read-only.

## 4. Auth & RBAC model
- Access token JWT (15 min), refresh token (7 d) opaque, stored hashed, rotated on use with reuse detection, delivered as httpOnly+Secure+SameSite cookie. Argon2id hashing. Optional TOTP MFA.
- **Platform role:** `super_admin` (user_roles, global).
- **Org roles** (per membership): Organization Admin, Database Administrator, Developer, Analyst, Viewer — mapped to permissions via `role_permissions`. Permissions are strings like `connection:create`, `query:execute`, `query:write`, `ai:generate`, `audit:read`.
- Tenant isolation: org is derived from the token's active-org claim + verified membership on every request; repositories require `org_id` argument (no unscoped tenant queries).

## 5. Frontend architecture (summary)
Feature-sliced: `features/<name>/{api,components,hooks,pages}`, shared `components/ui` (shadcn), `lib`, `routes`. Server state in TanStack Query; local UI state in React state/Context; theme via CSS variables (dark/light). Route guards read the permission set returned by `/auth/me`; these are UX only — the backend is authoritative.

## 6. Cross-cutting
Centralized exception handlers → RFC 7807-style error body `{code, message, details, request_id}`; structured JSON logging with secret redaction; request-ID middleware; OpenAPI docs at `/docs` (disabled in prod unless authenticated); health endpoints `/health/live`, `/health/ready`.

## 7. Deployment view (Stage 10)
Docker images (frontend nginx static, backend uvicorn/gunicorn) → Azure Container Apps (or App Service) · Azure Database for PostgreSQL Flexible Server · Azure Key Vault · Azure Cache for Redis · Azure Front Door/App Gateway (TLS, WAF) · Application Insights.

## 8. Decisions to confirm
1. **Refresh token transport:** httpOnly cookie (recommended) vs. JSON body.
2. **Async stack:** SQLAlchemy async + asyncpg for the app DB (recommended). Note: Alembic runs sync.
3. **Redis:** introduce for rate limiting/cache (recommended for production) vs. in-process only.
4. **Billing:** plan limits stored in DB, `BillingProvider` interface with a no-op implementation until a provider is chosen.
5. **Write operations:** disabled by default per connection; enabling needs a connection-level flag + role permission + per-statement confirmation token. OK?
6. **Email:** SMTP via env config (Mailpit locally, Azure Communication Services later).
7. **Super Admin scope:** platform-level only; sees metadata/usage, **not** tenant query results.
