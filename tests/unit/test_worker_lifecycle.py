from unittest.mock import MagicMock

import pytest

from app.errors import ConflictError
from app.k8s.worker_controller import ClusterWorkerController
from app.persistence.project_retention import change_state
from app.sandbox.models import ContainerSpec, MountSpec
from app.security.scope import ResourceScope


def test_suspended_dispatch(tmp_path, monkeypatch):
    monkeypatch.setattr('app.k8s.worker_controller.scratch_root', lambda: tmp_path)
    client = MagicMock()
    client.list_jobs.return_value = []
    image = 'registry.example/eda@sha256:' + 'a' * 64
    controller = ClusterWorkerController(client, image, 'work')
    mounts = []
    for name in ('design', 'scratch'):
        path = tmp_path / name
        path.mkdir()
        mounts.append(MountSpec(host_path=str(path), container_path='/src/' + name, read_only=name == 'design'))
    spec = ContainerSpec(job_id='a' * 32, attempt=1, fencing_token=2, tenant='t', project='p', workspace='w',
                         subject='u', owner='u', image=image, argv=('verilator', '--version'), mounts=tuple(mounts),
                         cpus=1, memory_mib=2048, user='10001:10001')

    def create(namespace, manifest):
        manifest['metadata'].update(uid='uid', resourceVersion='1')
        client.get_job.return_value = manifest
        return manifest

    client.create_job.side_effect = create
    ref = controller.create(spec, image=controller.resolve_image(image, pull=False), timeout_s=123)
    job = client.get_job.return_value
    pod = job['spec']['template']['spec']
    assert job['spec']['suspend'] and 'ttlSecondsAfterFinished' not in job['spec']
    assert not any('hostPath' in volume for volume in pod['volumes'])
    assert not pod['automountServiceAccountToken']
    assert controller.inspect(ref).state == 'created'
    client.patch_job.assert_not_called()
    job['spec']['parallelism'] = 2
    with pytest.raises(ConflictError):
        controller.start(ref, spec=spec, timeout_s=123)
    client.patch_job.assert_not_called()
    job['spec']['parallelism'] = 1
    controller.start(ref, spec=spec, timeout_s=123)
    assert client.patch_job.call_args.args[-1] == {'suspend': False}
    job['metadata']['uid'] = 'changed'
    with pytest.raises(ConflictError):
        controller.start(ref, spec=spec, timeout_s=123)
    client.patch_job.assert_called_once()


@pytest.mark.parametrize('state,target,revision,busy,ok', [
    ('active', 'trash', 1, True, False), ('active', 'archived', 1, False, True),
    ('archived', 'trash', 1, False, True), ('trash', 'active', 1, False, True),
    ('trash', 'archived', 1, False, False), ('active', 'trash', 0, False, False),
])
def test_retention(state, target, revision, busy, ok):
    db = MagicMock()
    db.fetch_one.side_effect = [{'project_id': 'p'}, {'state': state, 'revision': 1},
                                None, None, {'busy': 1} if busy else None, None]
    args = db, ResourceScope.project_scope('t', 'p'), 'user', target, revision
    if ok:
        change_state(*args)
        assert db.execute.call_count == 2
        assert db.execute.call_args.args[-1] == ('t', 'p', 2, target, 'user')
    else:
        with pytest.raises(ConflictError):
            change_state(*args)
        db.execute.assert_not_called()