"""Operator-only compute dispatch, policy pins and workspace projection."""
import json
from datetime import datetime
from unittest.mock import MagicMock, Mock

import pytest
from pydantic import ValidationError

from app.errors import ConfigurationError
from app.scheduling.compute import ComputeBinding, compute_views, load_bindings
from app.scheduling.compute_cli import dispatch, launch_spec
from app.security.scope import ResourceScope


def policy(**changes) -> ComputeBinding:
    raw = dict(scope="local/default/dev", host_id="private-host", cpus=2, memory_mib=4096,
               environment=dict(environment_id="eda1", name="Linux", status="active",
                                image_reference="example/eda", image_digest="sha256:" + "a" * 64,
                                toolchain={"tools": [{"name": "yosys", "version": "0.50"}]}))
    return ComputeBinding.model_validate_json(json.dumps({**raw, **changes}))


@pytest.mark.parametrize(("scheduler", "program", "waitflag"), [
    ("slurm", "srun", "--immediate=120"), ("lsf", "bsub", "-K"),
    ("sge", "qsub", "-sync"), ("pbs", "qsub", "block=true"),
])
def test_scheduler_uses_only_pinned_compute_command(scheduler, program, waitflag):
    binding = policy(scheduler=scheduler, queue="eda", ssh_alias="gateway")
    ssh = launch_spec(binding)
    assert ssh.executable == "ssh" and "-oStrictHostKeyChecking=yes" in ssh.fixed_args
    assert ssh.fixed_args[-5:] == ("gateway", "cda-compute", "accept", "eda1", binding.fingerprint)
    batch = launch_spec(binding, gateway=True)
    assert batch.executable == program and waitflag in batch.fixed_args
    assert batch.fixed_args[-4:] == ("cda-compute", "claim", "eda1", binding.fingerprint)
    assert not batch.allow_positionals and not batch.allowed_flags


@pytest.mark.parametrize("changes", [
    {"host_id": "-oProxyCommand"}, {"ssh_alias": "bad;id"}, {"scope": "bad/../dev"},
    {"scheduler": "slurm"}, {"queue": "eda"}, {"scheduler": "sge", "queue": "a b"},
    {"license_feature": "lic"}, {"cpus": 0}, {"command": "run"}, {"memory_mib": 0},
    {"desktop": "ETX", "desktop_url": "http://etx.example/"},
    {"desktop": "ETX", "desktop_url": "https://etx.example/?ticket=secret"},
    {"mount_root": "/mnt/../etc"}, {"stages": []}, {"stages": ["lint", "lint"]},
])
def test_reject_invalid_binding(changes):
    with pytest.raises(ValidationError):
        policy(**changes)


def test_catalogue_scope_integrity_and_redaction(tmp_path, monkeypatch):
    path = tmp_path / "compute.json"
    monkeypatch.setenv("CDA_COMPUTE_FILE", str(path))
    binding = policy(ssh_alias="secret-alias")
    raw = binding.model_dump(mode="json")
    path.write_text(json.dumps([raw]))
    views = compute_views(ResourceScope.workspace_scope("local", "default", "dev", "user:alice"))
    assert len(views) == 1 and views[0].via_ssh
    assert views[0].tools == ["yosys 0.50"]
    assert "secret-alias" not in views[0].model_dump_json()
    assert "private-host" not in views[0].model_dump_json()
    assert not compute_views(ResourceScope.workspace_scope("local", "other", "dev", "user:alice"))
    assert load_bindings()[0].fingerprint == policy(ssh_alias="secret-alias").fingerprint
    path.write_text(json.dumps([raw, raw]))
    with pytest.raises(ConfigurationError):
        load_bindings()


def test_fingerprint_and_scheduler_context(monkeypatch):
    binding = policy(scheduler="slurm", queue="eda", license_feature="vcs")
    assert "--licenses=vcs:1" in launch_spec(binding).fixed_args
    monkeypatch.delenv("SLURM_JOB_ID", raising=False)
    with pytest.raises(ConfigurationError, match="allocation"):
        dispatch(binding, "claim", binding.fingerprint)
    with pytest.raises(ConfigurationError, match="differs"):
        dispatch(binding, "accept", policy().fingerprint)
    with pytest.raises(ConfigurationError):
        launch_spec(policy(environment={**binding.environment.model_dump(mode="json"),
                                        "image_digest": "sha256:" + "0" * 64}))


def test_worker_claims_once_in_pinned_workspace_and_stops(monkeypatch, capsys):
    factory = Mock()
    factory.return_value.run_once.return_value = None
    monkeypatch.setattr("app.scheduling.serve.build_unified_worker", factory)
    monkeypatch.setenv("EDA_DOCKER_DIGEST", "")
    binding = policy()
    assert dispatch(binding, "dispatch", None) == 0
    assert factory.call_args.kwargs["workspace"] == ("local", "default", "dev")
    assert factory.call_args.kwargs["image"] == binding.environment.image_digest
    assert factory.call_args.kwargs["stage_kinds"] == binding.stages
    assert factory.call_args.kwargs["max_job_seconds"] == 8880
    factory.return_value.run_once.assert_called_once_with()
    factory.return_value.stop.assert_called_once_with()
    assert json.loads(capsys.readouterr().out)["claimed"] is False


def test_lost_connection_never_claims_success_or_retries(monkeypatch, capsys):
    executor = Mock()
    executor.return_value.run.return_value = Mock(timed_out=True, exit_code=1)
    monkeypatch.setattr("app.scheduling.compute_cli.ProcessExecutor", executor)
    assert dispatch(policy(ssh_alias="gateway"), "dispatch", None) == 1
    executor.return_value.run.assert_called_once()
    assert json.loads(capsys.readouterr().err)["launch"] == "unconfirmed"


def test_node_requirements_are_not_browser_fields(monkeypatch):
    binding = policy(uid=2017, gid=3017, mount_root="/mnt/company")
    monkeypatch.setattr("os.geteuid", lambda: 2017, raising=False)
    monkeypatch.setattr("os.getegid", lambda: 4000, raising=False)
    with pytest.raises(ConfigurationError, match="GID"):
        binding.require_node()
    monkeypatch.setattr("os.getegid", lambda: 3017, raising=False)
    monkeypatch.setattr("pathlib.Path.is_mount", lambda self: False)
    with pytest.raises(ConfigurationError, match="storage"):
        binding.require_node()
    assert binding.view().shared_storage and "/mnt/company" not in binding.view().model_dump_json()


def test_slot_filters_before_job_claim(monkeypatch):
    from app.scheduling.queue import JobQueue

    db = MagicMock()
    db.fetch_one.return_value = {"moment": datetime(2026, 1, 1)}
    db.fetch_all.return_value = []
    queue = JobQueue(db)
    for check in ("_verify_scheduler", "_verify_worker", "_lock_tenant", "_reserved_large"):
        monkeypatch.setattr(queue, check, Mock(return_value=None))
    scope = ResourceScope.workspace_scope("local", "default", "dev", "user:alice")
    worker = Mock(worker_id="worker", host_id="host", scope=scope)
    assert queue.claim_unified(worker=worker, session=worker, scheduler=Mock(), sessions=Mock(),
                               stage_kinds=("lint", "synthesis"), max_job_seconds=800) is None
    _, query, params = db.fetch_all.call_args.args
    assert "st.stage_kind IN (%s,%s)" in query and "requested_timeout_s)<=%s" in query
    assert params[0] == scope.scope_key and params[3:6] == ("lint", "synthesis", 800)
    assert query.count("%s") == len(params)


def test_standalone_rejects_mutable_image_or_missing_token(monkeypatch):
    from app.api.v3.standalone_runner import create_app

    monkeypatch.setenv("EDA_DOCKER_IMAGE", "vendor:latest")
    with pytest.raises(ConfigurationError):
        create_app()
    monkeypatch.setenv("EDA_DOCKER_IMAGE", "sha256:" + "b" * 64)
    monkeypatch.delenv("CDA_HTTP_CLI_RUNNER_TOKEN", raising=False)
    with pytest.raises(ValueError, match="strong keys"):
        create_app()


def test_runner_restart_never_resubmits_running_job(tmp_path, monkeypatch):
    from app.tools.eda.http_cli_runner import HTTPCLIRunner
    from app.tools.eda.remote_adapter import SubmitRequest

    digest = "sha256:" + "a" * 64
    request = SubmitRequest(design="fifo", top="fifo", entry_file="rtl/fifo.sv",
                            bundle_digest=digest, verification_digest=digest, input_digest=digest,
                            attempt_identity=digest, fencing_token=1, idempotency_key="interrupted", timeout_s=60)
    job = "cli-" + "a" * 32
    folder = tmp_path / job
    folder.mkdir()
    (folder / "request.json").write_bytes(request.body())
    (folder / "state.json").write_text(json.dumps({
        "remote_job_id": job, "state": "running", "attempt_identity": digest,
        "request_digest": HTTPCLIRunner._digest_json(request.model_dump(mode="json")),
    }))
    queued = Mock()
    monkeypatch.setattr(HTTPCLIRunner, "_queue_locked", queued)
    runner = HTTPCLIRunner(jobs_root=tmp_path)
    try:
        assert runner.query(job)["state"] == "unknown"
        assert runner.reconcile("interrupted", digest)["jobs"][0]["remote_job_id"] == job
        queued.assert_not_called()
    finally:
        runner.close()


def test_compute_api_authorizes_workspace_before_lookup(tmp_path, monkeypatch):
    from fastapi import FastAPI, HTTPException
    from fastapi.testclient import TestClient

    from app.api.v3.deps import get_context, get_identity
    from app.api.v3.task_resources import register_task_resource_routes
    from app.security.authorization import Action

    app = FastAPI()
    register_task_resource_routes(app, MagicMock())
    context, identity = Mock(), Mock()
    scope = ResourceScope.workspace_scope("local", "default", "dev", "user:alice")
    context.spaces.resolve_workspace.return_value = scope
    app.dependency_overrides[get_context] = lambda: context
    app.dependency_overrides[get_identity] = lambda: identity
    path = tmp_path / "compute.json"
    monkeypatch.setenv("CDA_COMPUTE_FILE", str(path))
    url = "/api/v3/workspaces/local/default/dev/compute-environments"
    with TestClient(app) as client:
        context.authz.authorize.side_effect = HTTPException(status_code=403)
        assert client.get(url).status_code == 403
        assert context.authz.authorize.call_args.args == (identity.principal, scope, Action.VIEW_EXECUTION)
        context.authz.authorize.side_effect = None
        path.write_text(json.dumps([policy(ssh_alias="private-login").model_dump(mode="json"),
                                    policy(scope="local/other/dev", environment={
                                        **policy().environment.model_dump(mode="json"), "environment_id": "foreign",
                                    }).model_dump(mode="json")]))
        response = client.get(url)
        assert [item["environment_id"] for item in response.json()] == ["eda1"]
        assert "private-login" not in response.text and "private-host" not in response.text
