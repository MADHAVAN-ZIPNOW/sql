import logging
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.errors import NotFound, register_error_handlers


@asynccontextmanager
async def lifespan(_: FastAPI):
    yield
    from app.gateways.external_db.pool_manager import pool_manager
    await pool_manager.close_all()


def create_app() -> FastAPI:
    s = get_settings()
    prod = s.app_env == "production"
    app = FastAPI(lifespan=lifespan, title="AI SQL Assistant API", version="0.1.0",
                  docs_url=None if prod else "/docs", redoc_url=None, openapi_url=None if prod else "/openapi.json")
    app.add_middleware(CORSMiddleware, allow_origins=s.cors_origin_list, allow_credentials=True,
                       allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                       allow_headers=["Authorization", "Content-Type", "X-Org-Id"])

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        request.state.request_id = request.headers.get("x-request-id") or uuid.uuid4().hex
        resp = await call_next(request)
        resp.headers["X-Request-ID"] = request.state.request_id
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "no-referrer"
        if prod:
            resp.headers["Strict-Transport-Security"] = "max-age=63072000; includeSubDomains"
        return resp

    register_error_handlers(app)
    app.include_router(api_router, prefix="/api/v1")
    if s.static_dir:
        _serve_frontend(app, Path(s.static_dir).resolve())
    logging.basicConfig(level=logging.INFO)
    return app


def _serve_frontend(app: FastAPI, root: Path) -> None:
    """The built React app, with the same headers nginx sends in the two-container setup."""
    csp = ("default-src 'self'; script-src 'self'; worker-src 'self' blob:; style-src 'self' 'unsafe-inline'; "
           "img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'self'; "
           "form-action 'self'; frame-ancestors 'none'")

    @app.get("/{path:path}", include_in_schema=False)
    async def frontend(path: str):
        if path.startswith("api/"):
            raise NotFound("Not found")
        file = (root / path).resolve()
        if not (file.is_relative_to(root) and file.is_file()):
            file = root / "index.html"  # unknown paths belong to the single-page app
        cache = "public, max-age=31536000, immutable" if path.startswith("assets/") and file.name != "index.html" else "no-cache"
        return FileResponse(file, headers={"Content-Security-Policy": csp, "Cache-Control": cache})


app = create_app()
