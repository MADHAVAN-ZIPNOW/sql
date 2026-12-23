# 04 — Development Roadmap & Security Risk Register

## Roadmap (each stage ends with tests + your approval)

| Stage | Scope | Exit criteria |
|---|---|---|
| 1 | Analysis, architecture, ERD, structure, docs | **You approve these docs** |
| 2 | Backend skeleton, Postgres (Docker), SQLAlchemy models, Alembic baseline + seeds, auth (register/login/refresh/logout/verify/reset/MFA), RBAC deps | Unit + integration + authz tests green; token rotation/reuse tests |
| 3 | Frontend scaffold, design system, theming, login/register/forgot, app shell, API client | Component + form tests; Playwright login flow |
| 4 | Organizations, invitations, members, workspaces; connections CRUD + encrypted creds + test + pooling | Tenant-isolation tests; credentials never in responses/logs (tested) |
| 5 | Schema introspection (PG + MySQL), snapshot cache, explorer UI + relationships | Integration tests against real PG/MySQL containers |
| 6 | Claude integration, prompt builder, relevant-schema selection, explain/optimize/fix, chat | Tests with recorded fixtures + a live smoke test with your API key |
| 7 | SQLGlot validation engine, execution gateway, limits/timeouts, write confirmation, results grid, export | Large adversarial SQL corpus; read-only enforcement tests |
| 8 | History, saved queries/folders/shares, charts, dashboards | API + E2E tests |
| 9 | Admin, monitoring, audit, security events, usage + plan limits, billing port | Quota tests, audit immutability test |
| 10 | Full test pass, security review, Docker, CI/CD, Azure (Bicep) | Pen-test checklist passed; deployed to staging |

Process rules: a feature is "done" only with passing tests; I update `docs/PROGRESS.md` every stage; no mock data in place of real functionality; integrations (Claude, MySQL, SMTP) are only claimed working after a real test.

## Security risks & mitigations

| # | Risk | Mitigation |
|---|---|---|
| 1 | **Destructive/unauthorized SQL** from AI or user | SQLGlot AST allow-list (SELECT only by default), single statement, deny functions/`INTO OUTFILE`/`COPY`; read-only DB user + read-only transaction; re-validate on execute; write confirmation tokens bound to SQL hash |
| 2 | **Prompt injection** (malicious schema comments / data / user text steering the LLM) | LLM output treated as untrusted; no row data sent to LLM; schema text sanitized and delimited; validator is the only authority |
| 3 | **Resource exhaustion** (cartesian joins, huge results) | Statement timeout, row/byte caps, forced LIMIT, per-user concurrency cap, pool limits, plan quotas |
| 4 | **Cross-tenant data access** | `org_id` mandatory in repositories, composite FKs, optional Postgres RLS, dedicated isolation test suite, IDs never trusted without org check (IDOR tests) |
| 5 | **Credential theft** (customer DB passwords) | AES-256-GCM envelope encryption, KEK in Key Vault, decrypt only in gateway, redacted logs, API never returns secrets, rotate-key support |
| 6 | **SSRF via connection host** (attacker points "database" at internal network/metadata endpoint) | Resolve host and block private/loopback/link-local ranges in production (configurable allow-list for self-hosted/dev), port allow-list, connect timeout |
| 7 | **Auth attacks** (brute force, token theft, replay) | Argon2id, lockout + rate limit, short-lived JWT, rotating hashed refresh tokens w/ reuse detection, httpOnly cookies, optional MFA, uniform error messages |
| 8 | **XSS / CSRF** | React escaping, strict CSP, SameSite cookies + CSRF token on cookie-auth endpoints, no `dangerouslySetInnerHTML` |
| 9 | **Information leakage** | Generic 500s, no stack traces/driver errors verbatim (sanitized), secret-redacting logger, security headers (HSTS, nosniff, frame-ancestors) |
| 10 | **Sensitive data exposure in results** | Column deny-list + masking per connection permission; query history stores SQL, not results; exports audited |
| 11 | **LLM cost abuse / key leakage** | Key only in env/Key Vault, per-plan AI quotas, per-user rate limit, token caps |
| 12 | **Audit tampering** | Append-only table (trigger), separate DB role for writes, monthly partitions, export to Azure Monitor |
| 13 | **Supply chain / dependency vulns** | Pinned lockfiles, Dependabot, `pip-audit`/`npm audit` + container scan in CI |
| 14 | **Privilege escalation via RBAC bugs** | Permission checks only in service layer through one `PolicyService`; negative authorization test per endpoint (generated matrix) |

### Residual limitation to be aware of
SQL parsing cannot be perfect across all dialect quirks. That is why the **database-level read-only user and read-only transaction are mandatory layers**, not optional; the connection wizard will check and warn if the supplied DB account has write privileges.
