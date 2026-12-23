# AI SQL Query Assistant

Ask questions in plain language; the app generates, validates, runs (read-only) and explains SQL against your PostgreSQL or MySQL databases. Multi-tenant, role-based, audited.

- **Backend:** FastAPI, SQLAlchemy, Alembic, SQLGlot, Argon2, JWT. Layers: `api` -> `services` -> `repositories` -> `models`; customer databases only via `gateways/external_db`, the LLM only via `gateways/llm`.
- **Frontend:** React, TypeScript (strict), Vite, Tailwind, TanStack Query, Recharts, Monaco.
- **Docs:** `docs/01`-`04` design, `docs/05-security-review.md`, `docs/06-deployment.md`, `docs/PROGRESS.md` (status and known gaps).

## Develop
```
docker compose -f infra/docker-compose.dev.yml up -d   # dev Postgres (55432) and MySQL (53500); adjust to your infra file
cd backend; python -m venv .venv; .venv\Scripts\pip install -r requirements-dev.txt
alembic upgrade head; uvicorn app.main:app --reload
cd frontend; npm ci; npm run dev
```
Configuration is environment variables only (see `backend/app/core/config.py`); never commit secrets. Without `ANTHROPIC_API_KEY` the AI endpoints return 503.

## Test
- Backend: `cd backend; .venv\Scripts\python -m pytest -q` (needs the dev Postgres and MySQL; about 12 minutes).
- Frontend (run from PowerShell on Windows): `npx tsc -b`, `npx vitest run`, `npx oxlint`, `npx playwright test`.
- Production-image smoke: `npx playwright test -c playwright.stack.config.ts` against the compose stack.

## Deploy
See `docs/06-deployment.md`. The backend must run as a single replica.
