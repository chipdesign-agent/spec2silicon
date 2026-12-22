"""持久物理优化轮询；不占 EDA 作业租约，不重建存储。"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, suppress

from app.observability.logging import get_logger
from app.security.scope import ResourceScope


def install_optimization_worker(app, service) -> None:
    previous = app.router.lifespan_context
    logger = get_logger("physical.optimization.worker")

    def tick() -> None:
        for session in service.store.pending():
            try:
                scope = ResourceScope.model_validate(session.model["resource_scope"])
                service.advance(scope, session.session_id)
            except Exception as exc:
                logger.warning(
                    "optimization tick deferred",
                    extra={"session_id": session.session_id, "error_type": type(exc).__name__},
                )

    async def poll() -> None:
        while True:
            try:
                await asyncio.to_thread(tick)
            except Exception as exc:
                logger.warning("optimization queue unavailable", extra={"error_type": type(exc).__name__})
            await asyncio.sleep(3)

    @asynccontextmanager
    async def lifespan(current):
        async with previous(current) as state:
            task = asyncio.create_task(poll())
            try:
                yield state
            finally:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task

    app.router.lifespan_context = lifespan
