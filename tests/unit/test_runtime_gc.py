from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock

import pytest

from app.sandbox.models import ContainerRef
from app.sandbox.runtime_adapter import RuntimeContainerState
from app.sandbox.runtime_gc import ExecutionGate, RuntimeGC


@pytest.fixture
def setup_gc(tmp_path, monkeypatch):
    monkeypatch.delenv('CDA_SANDBOX_KEEP_CONTAINERS', raising=False)
    db, runtime = MagicMock(), MagicMock()
    labels = {'cda.managed': '1', 'cda.scope': 't/p/w', 'cda.tenant': 't', 'cda.subject': 'u',
              'cda.job': 'j', 'cda.owner': 'user:owner', 'cda.attempt': '1', 'cda.fencing': '2'}
    ref = ContainerRef(container_id='id', name='job', image='img', labels=labels)
    runtime.list_managed.return_value = (ref,)
    finished = datetime.now(UTC) - timedelta(days=1)
    runtime.inspect.return_value = RuntimeContainerState(container_id='id', labels=labels,
                                                         state='exited', finished_at=finished)
    (tmp_path / 'run.log').write_text('log')
    row = dict(job_id='j', attempt=1, fencing_token=2, owner_subject='user:owner', subject='u', tenant_id='t',
               project_id='p', workspace_id='w', container_id='id', container_name='job', host_id='h',
               lease_subject='u', released_at=finished, finished_at=finished, state='exited', log_ref='run.log')
    db.fetch_all.return_value = [row]
    return RuntimeGC(runtime, ExecutionGate(db, 'h', tmp_path)), row


def test_archive_must_match_before_removal(setup_gc, tmp_path, monkeypatch):
    from dataclasses import replace
    from app.storage.artifact_store import ArtifactStore

    gc, row = setup_gc
    row['scope_key'] = 't/p/w'
    store = ArtifactStore(tmp_path / 'objects')
    gc = replace(gc, gate=replace(gc.gate, artifacts=store))
    ref = gc.runtime.list_managed.return_value[0]
    gc.gate.database.fetch_all.side_effect = lambda _, sql, args: [row] if 'platform_executions' in sql else []
    assert not gc.gate.eligible(ref, archive=False)
    assert gc.gate.eligible(ref)
    assert gc.gate.eligible(ref, archive=False)
    monkeypatch.setattr(store, 'read_authoritative_bytes', lambda *a, **kw: b'corrupt')
    assert gc.scan(apply=True)[0]['result'] == 'unverified'
    gc.runtime.remove.assert_not_called()


def test_preview_apply_and_recheck(setup_gc):
    gc, row = setup_gc
    assert gc.scan()[0]['result'] == 'eligible'
    gc.runtime.remove.assert_not_called()
    gc.gate.database.fetch_all.side_effect = [[row], [], [row], [row]]
    assert gc.scan(apply=True)[0]['result'] == 'unverified'
    gc.runtime.remove.assert_not_called()
    assert gc.scan(apply=True)[0]['result'] == 'removed'
    gc.runtime.remove.assert_called_once()
    gc.runtime.stop.assert_not_called()


@pytest.mark.parametrize('patch', [dict(released_at=None), dict(host_id='other'), dict(owner_subject='other'),
                                   dict(fencing_token=3), dict(log_ref='absent'), dict(project_id='p2'),
                                   dict(state='running'), dict(container_name='other')])
def test_ledger_protection(setup_gc, patch):
    gc, row = setup_gc
    row.update(patch)
    assert gc.scan(apply=True)[0]['result'] == 'unverified'
    gc.runtime.remove.assert_not_called()


def test_retry_and_debug_retention(setup_gc, monkeypatch):
    gc, _ = setup_gc
    gc.gate.database.fetch_all.side_effect = RuntimeError('private details')
    assert gc.scan(apply=True)[0]['result'] == 'unconfirmed:RuntimeError'
    monkeypatch.setenv('CDA_SANDBOX_KEEP_CONTAINERS', '1')
    assert gc.scan(apply=True)[0]['result'] == 'debug_retention'
    gc.runtime.remove.assert_not_called()


@pytest.mark.parametrize('patch', [dict(state='running'), dict(finished_at=None), dict(labels={}),
                                   dict(container_id='replaced')])
def test_runtime_protection(setup_gc, patch):
    gc, _ = setup_gc
    gc.runtime.inspect.return_value = gc.runtime.inspect.return_value.model_copy(update=patch)
    gc.scan(apply=True)
    gc.runtime.remove.assert_not_called()
    gc.runtime.stop.assert_not_called()
