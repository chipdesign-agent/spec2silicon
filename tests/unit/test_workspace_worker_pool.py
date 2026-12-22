from contextlib import nullcontext
from unittest.mock import Mock

from app.errors import ResourceNotFoundError
from app.scheduling.workspace_pool import WorkspaceWorkerPool


def test_pool_rotates_scopes_and_reuses_workers() -> None:
    keys = [f"local/p-{index}/dev" for index in range(5)]
    database = Mock()
    database.connection.side_effect = lambda: nullcontext(None)
    database.fetch_one.side_effect = lambda _conn, _query, params: next(
        ({"scope_key": key} for key in keys if key > params[1]), None
    )
    workers = {}

    def build(scope, worker_id):
        worker = Mock(stopped=False)
        worker.run_once.return_value = worker_id
        workers[scope] = worker
        return worker

    pool = WorkspaceWorkerPool(database, tenant="local", host_id="dev-host", build_worker=build)
    first = pool.run_once()
    worker = workers[("local", "p-0", "dev")]
    others = [pool.run_once() for _ in range(4)]
    assert len(set([first, *others])) == 5
    worker.retire_idle.assert_called_once()
    assert pool.run_once() == first
    assert worker is not workers[("local", "p-0", "dev")]
    pool.stop()
    workers[("local", "p-0", "dev")].stop.assert_called_once()
    assert pool.run_once() is None


def test_pool_skips_archived_workspace_and_reuses_active_worker() -> None:
    database = Mock()
    database.connection.side_effect = lambda: nullcontext(None)
    database.fetch_one.side_effect = [
        {"scope_key": "local/archived/dev"}, {"scope_key": "local/current/dev"},
        None, {"scope_key": "local/current/dev"},
    ]
    worker = Mock(stopped=False)
    build = Mock(side_effect=[ResourceNotFoundError("archived"), worker])
    pool = WorkspaceWorkerPool(database, tenant="local", host_id="dev-host", build_worker=build)
    assert pool.run_once() is None
    assert pool.run_once() is worker.run_once.return_value
    assert pool.run_once() is worker.run_once.return_value
    assert build.call_count == 2
    assert worker.run_once.call_count == 2
