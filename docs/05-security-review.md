# Security review (Stage 10)

Maps each row of the threat model in `04-roadmap-and-security.md` to what is built and what evidence exists. "Tested" means an automated test or a run against the real stack; "Not done" means exactly that. This is a self-review by the developers, **not** an independent penetration test.

| # | Threat | Status | Evidence | Residual risk |
|---|---|---|---|---|
| 1 | Destructive / unauthorized SQL | Mitigated | SQLGlot validator (single SELECT statement, function/clause denylist) plus a DB-enforced read-only transaction (PostgreSQL `READ ONLY`, MySQL `START TRANSACTION READ ONLY`). Adversarial corpus tests (Stage 7). Write execution is not built; all non-SELECT is rejected. | Defence in depth relies on the read-only transaction. Customers should still connect with a read-only DB user. |
| 2 | Prompt injection | Partly mitigated | Model output is treated as untrusted and goes through the same validator. No row data is sent to the model. | **The live Claude API has never been exercised** (no key); only a fake model was tested. Injection resistance with a real model is unmeasured. |
| 3 | Resource exhaustion | Mitigated | Statement timeout, row cap (min of connection, hard cap and plan cap), forced LIMIT, pool limits, plan quotas (402). Tested. | Quota check is read-then-write, so simultaneous requests can overshoot by a few units. No per-user concurrency cap. |
| 4 | Cross-tenant access | Mitigated | Repositories require `organization_id`; cross-tenant ids return 404; isolation and IDOR tests. | No Postgres row-level security; isolation depends on the application layer. |
| 5 | Credential theft | Mitigated | AES-256-GCM envelope encryption (per-value DEK wrapped by the KEK from `ENCRYPTION_KEY`; Key Vault secret in the Azure template). Decrypted only in the gateway; tests assert secrets are absent from responses and logs. | The key id is in the format but there is no tooling to rotate the KEK. The KEK is an app secret, not an HSM-held key. |
| 6 | SSRF via connection host | Mitigated | Host resolved and private/loopback/link-local ranges blocked in production (`ALLOW_PRIVATE_DB_HOSTS=false`). Tested. | DNS rebinding (TOCTOU): the driver resolves again when it connects. Not fixed. |
| 7 | Auth attacks | Mitigated | Argon2id, lockout, rate limits, 15-minute JWT in memory, rotating hashed refresh cookie, MFA. Forged `X-Forwarded-For` does not evade the limiter (checked against the production stack with `TRUSTED_PROXY_HOPS=1`). | Limiter and lockout counters are in memory: the backend must run as **one replica**. Restart resets counters. |
| 8 | XSS / CSRF | Mitigated | Strict CSP (no inline script; verified in a real browser against the production images with zero violations), no `dangerouslySetInnerHTML`. State-changing endpoints require the bearer header; only refresh/logout use the cookie, which is `SameSite=strict` and path-scoped. | There is no separate CSRF token; the design does not need one, but it relies on `SameSite` support. |
| 9 | Information leakage | Mitigated | Generic 500s, sanitized DB errors, `/docs` and OpenAPI disabled in production (404), security headers incl. HSTS. SMTP errors are logged without body or recipient. | Server logs may still contain fragments of customer database error messages. |
| 10 | Sensitive data in results | Partly | History stores a SQL hash/SQL, not results; exports are audited; CSV formula injection neutralised. | **Table/column allow-lists and masking are not enforced.** Anyone allowed to run queries on a connection can read what the DB user can read. |
| 11 | LLM cost abuse / key leakage | Mitigated | Key only from env / Key Vault, per-plan AI quota, rate limits. | Token use is recorded but not capped; the cost bound is the monthly request count. |
| 12 | Audit tampering | Partly | `audit_logs` is append-only through a DB trigger that blocks UPDATE/DELETE (tested). | The trigger is the only control. A DB owner can drop it. No separate write-only role, no partitions, no export to Azure Monitor, no retention policy. |
| 13 | Supply chain | Mitigated | Pinned `requirements.txt` and lockfile. `pip-audit`: clean. `npm audit`: 0 (needed a `dompurify` override for Monaco). Bandit: only reviewed false positives. CI runs these plus Trivy on the images. | **CI workflows have never run** (no GitHub repository here). Dependabot config added (`.github/dependabot.yml`), untested until the repo is on GitHub. |
| 14 | RBAC privilege escalation | Mitigated | Permissions are checked by dependencies on each route. A generated route matrix (75 tests) enumerates every route: none is reachable without a token, and a viewer gets 403 wherever a permission is required. Allow-lists of public/authenticated-only routes are checked against drift. | There is no single `PolicyService` as the threat model proposed; checks are route dependencies plus a few in-service checks. The matrix covers authentication and one low-privilege role, not every role pair. |

## Production guards

Production (`APP_ENV=production`) refuses to start if rate limiting is off, if unpaid plan upgrades are allowed, or if SMTP is not configured. The previous log-only email sender wrote one-time tokens to the log and was removed from production use.

## Findings fixed in this stage

- Inline theme script was blocked by the strict CSP, which would have silently broken dark-mode persistence in production. Found by the browser smoke test; moved to a same-origin script.
- Email was log-only and leaked verify/reset/invite tokens into logs. Replaced with a tested SMTP sender (header-injection safe, no user enumeration).
- Client IP was taken from the raw peer, so every user behind a proxy shared one rate-limit bucket. Added `TRUSTED_PROXY_HOPS`.
- Monaco's bundled DOMPurify had a high-severity advisory; overridden.

## Not verified

- Live Claude API behaviour.
- The Azure Bicep template compiles but has **not been deployed**; the `TRUSTED_PROXY_HOPS=3` default for Azure Container Apps is a reasoned guess, not an observed value.
- GitHub Actions workflows were only parsed, never executed.
- No load test and no external penetration test.
