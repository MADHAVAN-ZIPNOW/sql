# Deployment

Status: the compose stack was built and tested locally (production images, browser smoke test, real SMTP delivery to Mailpit). The Azure template compiles but **has not been deployed**; treat the first Azure deploy as a trial run.

## Images
- `backend/Dockerfile`: Python 3.12, non-root (uid 10001), `APP_ENV=production`, healthcheck `/api/v1/health/live`.
- `frontend/Dockerfile`: builds with Node, serves with unprivileged nginx (port 8080). nginx proxies `/api/` to `BACKEND_URL` and sets the CSP and other security headers.

## Local / single-host (Docker Compose)
1. `cp infra/stack.env.example infra/stack.env` and fill in every value (generation hints inside). Never commit it.
2. `docker compose -p sqlstack --env-file infra/stack.env -f infra/docker-compose.yml up -d --build`
3. App on `http://127.0.0.1:${WEB_PORT:-8080}`. Mailpit (catches all email) on `http://127.0.0.1:8025`.
Migrations run as the one-shot `migrate` service before the backend starts; the app never migrates itself.
For real mail, set `SMTP_*`/`EMAIL_FROM` and drop the `mail` service. Serve it behind TLS: cookies are `Secure` and HSTS is on.

## Azure (`infra/azure/main.bicep`)
Container Apps + Postgres Flexible Server + Key Vault + ACR + Log Analytics, with a managed identity.
1. **Pass 1** (`deployApps=false`): creates the registry, Key Vault, database and environment. Secrets (`jwtSecret`, `encryptionKey`, DB password, optional `anthropicApiKey`, `smtpPassword`) go in as secure parameters; generate them fresh.
2. Build and push images (`deploy-azure.yml`, or `az acr build`).
3. **Pass 2** (`deployApps=true`): creates backend (internal ingress), web (external ingress) and the `migrate` job.
4. Run the migrate job, then update the apps.
Required parameters beyond secrets: `smtpHost`, `emailFrom`.

## Constraints you must know
- **Backend = exactly one replica.** The rate limiter and lockout counters are in memory; more replicas multiply the limits and split lockout state. Scaling out needs a shared store (Redis) first.
- **`TRUSTED_PROXY_HOPS`** must equal the number of proxies you control in front of the backend: 1 for the bundled nginx, default 3 in the Azure template (Front end ingress + nginx + …, **unverified**). Too high lets clients forge their IP; too low makes users share one bucket. Check by sending a forged `X-Forwarded-For` and confirming the limiter still counts you by your real address.
- Production refuses to start with rate limiting off, unpaid upgrades on, or no SMTP.
- Billing has no payment provider; paid-plan changes return 402 in production.
- Recommended, not built: a separate low-privilege DB role for the app (no ability to drop the audit trigger), audit export, backups/retention policy for the app DB.

## AI provider
`LLM_PROVIDER=anthropic` (default) uses `ANTHROPIC_API_KEY`. `LLM_PROVIDER=claude_subscription` uses a `claude setup-token` token through the Claude Agent SDK; it is for personal local testing only (Anthropic's terms do not allow serving other users through a subscription login) and production refuses to start with it. The SDK is in `requirements-dev.txt` only, so production images do not contain it. The subscription path is covered by tests with the SDK faked; it has not been run against a real token.
