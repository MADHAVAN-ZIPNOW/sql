# 03 — Folder Structure & API Architecture

## Repository layout

```
sql/
├─ docs/                       architecture, ERD, API, roadmap, security, PROGRESS.md
├─ backend/
│  ├─ app/
│  │  ├─ main.py               app factory, middleware, exception handlers
│  │  ├─ api/
│  │  │  ├─ deps.py            current_user, current_org, require_permission, db session
│  │  │  ├─ middleware/        request_id, security_headers, rate_limit
│  │  │  └─ v1/
│  │  │     ├─ router.py
│  │  │     └─ endpoints/      auth, users, organizations, members, connections,
│  │  │                        schema, ai, queries, saved_queries, folders, dashboards,
│  │  │                        analytics, admin, subscriptions, health
│  │  ├─ schemas/              Pydantic request/response models (per domain)
│  │  ├─ services/             auth, org, membership, rbac, connection, schema,
│  │  │                        ai/(llm_client, prompt_builder, sql_extractor),
│  │  │                        sql_validation/(policy, rules, dialects),
│  │  │                        execution, history, saved_query, visualization,
│  │  │                        audit, usage, subscription, billing/(provider port), email
│  │  ├─ gateways/             external_db/(base, postgres, mysql, pool_manager)  ← only place touching customer DBs
│  │  ├─ repositories/         one per aggregate; all tenant queries take org_id
│  │  ├─ models/               SQLAlchemy models (mirror 02-database-erd.md)
│  │  ├─ core/                 config (pydantic-settings), security (jwt, argon2),
│  │  │                        crypto (envelope encryption), errors, logging, constants
│  │  ├─ db/                   session, base, seed
│  │  └─ prompts/              versioned prompt templates (text files)
│  ├─ alembic/ (env.py, versions/)
│  ├─ tests/
│  │  ├─ unit/  integration/  security/  tenant_isolation/  sql_validation/
│  │  └─ conftest.py           (testcontainers: Postgres + MySQL)
│  ├─ pyproject.toml  .env.example  Dockerfile  importlinter.ini
├─ frontend/
│  ├─ src/
│  │  ├─ main.tsx  App.tsx
│  │  ├─ routes/               router, ProtectedRoute, PermissionGate
│  │  ├─ pages/                Login, Register, ForgotPassword, Dashboard, AIAssistant,
│  │  │                        SQLEditor, Connections, SchemaExplorer, History, SavedQueries,
│  │  │                        Analytics, Team, OrgSettings, Profile, Subscription, Admin
│  │  ├─ features/             auth, organizations, connections, schema, assistant,
│  │  │                        editor, results, charts, history, saved-queries, admin, billing
│  │  │                        (each: api/ components/ hooks/ types.ts)
│  │  ├─ components/
│  │  │  ├─ ui/                shadcn primitives
│  │  │  ├─ layout/            AppShell, Sidebar, Topbar, ThemeToggle
│  │  │  └─ shared/            DataGrid, EmptyState, ErrorState, Skeletons, ConfirmDialog
│  │  ├─ lib/                  apiClient (single fetch wrapper), queryClient, utils, zod schemas
│  │  ├─ hooks/  styles/  types/
│  ├─ tests/ (vitest + Testing Library)   e2e/ (Playwright)
│  ├─ vite.config.ts  tsconfig.json (strict)  tailwind.config.ts  Dockerfile  nginx.conf
├─ infra/
│  ├─ docker-compose.yml  docker-compose.dev.yml (postgres, mysql sample, redis, mailpit)
│  ├─ azure/ (bicep)      github workflows (.github/workflows)
└─ README.md
```

## API architecture

- Base `/api/v1`, JSON, OpenAPI at `/docs`. Auth: `Authorization: Bearer <access>`; refresh via httpOnly cookie.
- Active tenant is taken from the token claim `org`, validated against membership each request (header `X-Org-Id` optional for switching, always re-verified).
- Pagination: `?page=1&page_size=25` → `{items, total, page, page_size}` (cursor pagination for history/audit).
- Errors: `{ "error": { "code": "SQL_BLOCKED", "message": "...", "details": {...}, "request_id": "..." } }`. 400 validation, 401, 403, 404, 409, 422, 429, 500 (generic message only).
- Rate limits: per-IP on auth endpoints, per-user on AI/execute, plan-based quotas return 402/429 with `code: QUOTA_EXCEEDED`.

| Group | Endpoints | Permission |
|---|---|---|
| **Auth** | POST `/auth/register` `/login` `/refresh` `/logout` `/verify-email` `/forgot-password` `/reset-password`; POST `/auth/mfa/setup` `/mfa/verify`; GET `/auth/me` | public / authenticated |
| **Users** | GET/PATCH `/users/me`; POST `/users/me/change-password` | self |
| **Organizations** | GET/POST `/organizations`; GET/PATCH `/organizations/{id}`; GET/POST `/organizations/{id}/members`; PATCH/DELETE `/organizations/{id}/members/{uid}`; POST `/organizations/{id}/invitations`; POST `/invitations/accept`; CRUD `/organizations/{id}/workspaces` | `org:*`, `member:*` |
| **Connections** | GET/POST `/connections`; GET/PATCH/DELETE `/connections/{id}`; POST `/connections/test`; POST `/connections/{id}/test`; GET `/connections/{id}/health`; GET `/connections/{id}/schema`; POST `/connections/{id}/schema/refresh`; GET/PUT `/connections/{id}/permissions` | `connection:*` |
| **AI** | POST `/ai/generate-sql`; POST `/ai/explain-sql`; POST `/ai/optimize-sql`; POST `/ai/fix-sql`; POST `/ai/chat`; GET `/ai/conversations`, `/ai/conversations/{id}` | `ai:generate` |
| **Queries** | POST `/queries/validate`; POST `/queries/execute`; POST `/queries/execute/confirm` (writes); GET `/queries/history`; GET/DELETE `/queries/history/{id}`; GET `/queries/export?format=csv\|xlsx` | `query:execute`, `query:write` |
| **Saved queries** | CRUD `/saved-queries`; CRUD `/saved-queries/folders`; POST `/saved-queries/{id}/share` | `saved_query:*` |
| **Dashboards** | CRUD `/dashboards`, `/dashboards/{id}/widgets` | `dashboard:*` |
| **Analytics** | GET `/analytics/dashboard`; GET `/analytics/usage` | `analytics:read` |
| **Subscriptions** | GET `/subscriptions/plans`; GET `/subscriptions/current`; POST `/subscriptions/change-plan` (stub until provider) | `billing:manage` |
| **Admin** | GET `/admin/users`, `/admin/organizations`, `/admin/audit-logs`, `/admin/security-events`, `/admin/usage`, `/admin/query-monitor` | `audit:read` / super_admin |
| **Health** | GET `/health/live`, `/health/ready` | public |

Export note: CSV/XLSX export re-executes with the same validation (or streams from a short-lived server cache) — never from client-supplied data.
