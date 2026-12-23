"""In-memory sliding-window limiter (single instance). Replaced by Redis-backed limiter before multi-instance deploy."""
import time
from collections import defaultdict, deque

from fastapi import Request

from app.core.config import get_settings
from app.core.errors import RateLimited

_hits: dict[str, deque[float]] = defaultdict(deque)
ENABLED = True


def reset() -> None:
    _hits.clear()


def client_ip(request: Request, hops: int | None = None) -> str:
    """The caller's IP. Behind `hops` trusted proxies that each append to X-Forwarded-For, the client is the hops-th entry from the
    RIGHT: anything further left was supplied by the caller and can be forged. With hops=0 the header is ignored entirely."""
    n = get_settings().trusted_proxy_hops if hops is None else hops
    if n > 0:
        parts = [p.strip() for p in request.headers.get("x-forwarded-for", "").split(",") if p.strip()]
        if len(parts) >= n:
            return parts[-n][:64]
    return request.client.host if request.client else "unknown"


def limit(name: str, max_calls: int, window_s: int):
    async def dep(request: Request) -> None:
        if not ENABLED or not get_settings().rate_limit_enabled:
            return
        key, now = f"{name}:{client_ip(request)}", time.monotonic()
        q = _hits[key]
        while q and now - q[0] > window_s:
            q.popleft()
        if len(q) >= max_calls:
            raise RateLimited("Too many requests, please retry later")
        q.append(now)
    return dep
