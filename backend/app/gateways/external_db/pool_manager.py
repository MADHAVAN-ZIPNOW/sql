"""Per-connection pool cache. Pools are isolated per connection id and rebuilt when credentials change."""
import asyncio
import uuid

from app.gateways.external_db import drivers
from app.gateways.external_db.base import Target


class PoolManager:
    def __init__(self) -> None:
        self._pools: dict[uuid.UUID, tuple[tuple, object]] = {}
        self._lock = asyncio.Lock()

    async def get(self, conn_id: uuid.UUID, target: Target):
        async with self._lock:
            cached = self._pools.get(conn_id)
            if cached and cached[0] == target.fingerprint():
                return cached[1]
            if cached:
                await self._close(cached[1])
            pool = await drivers.create_pool(target)
            self._pools[conn_id] = (target.fingerprint(), pool)
            return pool

    async def evict(self, conn_id: uuid.UUID) -> None:
        async with self._lock:
            cached = self._pools.pop(conn_id, None)
        if cached:
            await self._close(cached[1])

    async def close_all(self) -> None:
        for cid in list(self._pools):
            await self.evict(cid)

    def size(self) -> int:
        return len(self._pools)

    @staticmethod
    async def _close(pool) -> None:
        if hasattr(pool, "wait_closed"):  # aiomysql
            pool.close()
            await pool.wait_closed()
        else:
            await pool.close()


pool_manager = PoolManager()
