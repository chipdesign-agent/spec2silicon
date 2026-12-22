"""Share one local EDA toolchain across queues without sharing execution authority."""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable
from hashlib import sha256
from threading import Lock

from app.errors import ConflictError, ResourceNotFoundError
from app.persistence.platform_db import PlatformDatabase
from app.scheduling.models import JobRecord
from app.scheduling.unified_worker import UnifiedWorkerLoop

Workspace = tuple[str, str, str]


class WorkspaceWorkerPool:
    """Poll one workspace at a time and retain at most four idle worker sessions."""

    def __init__(
        self, database: PlatformDatabase, *, tenant: str, host_id: str,
        build_worker: Callable[[Workspace, str], UnifiedWorkerLoop],
    ) -> None:
        self._database = database
        self._tenant = tenant
        self._host_id = host_id
        self._build_worker = build_worker
        self._after = ""
        self._workers: OrderedDict[str, UnifiedWorkerLoop] = OrderedDict()
        self._lock = Lock()
        self._stopping = False

    def _next_scope(self) -> str | None:
        with self._database.connection() as conn:
            query = (
                "SELECT scope_key FROM platform_unified_runs WHERE scope_key LIKE %s ESCAPE '=' AND scope_key>%s "
                "AND (state IN ('QUEUED','RUNNING') OR "
                "(state IN ('FAILED','BLOCKED','TIMEOUT','CANCELED') AND manifest_ref_json IS NULL)) "
                "ORDER BY scope_key LIMIT 1"
            )
            prefix = self._tenant.replace("_", "=_") + "/%"
            row = self._database.fetch_one(conn, query, (prefix, self._after))
            if row is None and self._after:
                row = self._database.fetch_one(conn, query, (prefix, ""))
        self._after = row["scope_key"] if row else ""
        return self._after or None

    def run_once(self) -> JobRecord | None:
        with self._lock:
            if self._stopping or (key := self._next_scope()) is None:
                return None
            worker = self._workers.get(key)
            if worker is not None and worker.stopped:
                worker.retire_idle()
                del self._workers[key]
                worker = None
            if worker is None:
                if len(self._workers) >= 4:
                    oldest = next(iter(self._workers))
                    self._workers[oldest].retire_idle()
                    del self._workers[oldest]
                tenant, project, workspace = key.split("/")
                identity = sha256(f"{self._host_id}/{key}".encode()).hexdigest()[:32]
                try:
                    worker = self._build_worker((tenant, project, workspace), f"workspace-{identity}")
                except (ConflictError, ResourceNotFoundError):
                    # Another generation may still be expiring, or the project
                    # may have been archived since the run was enqueued.
                    return None
                self._workers[key] = worker
            self._workers.move_to_end(key)
        return worker.run_once()

    def stop(self) -> None:
        with self._lock:
            self._stopping = True
            workers = tuple(self._workers.values())
        for worker in workers:
            worker.stop()
