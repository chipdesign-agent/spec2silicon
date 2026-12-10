"""设计管理 v3 路由的真实存储集成（阶段十三 P1-A）。

与 ``tests/unit/test_design_api_v3.py`` 的分工：那边用内存替身验证路由语义，
这里让 **真实** ``DesignStore`` + ``DesignService`` + MySQL + MinIO 走完整 HTTP：

* 保存草稿是真 CAS（陈旧版本 409，行不被覆盖）；
* 提交走真实字节落盘与 ``UNIQUE(design_id, snapshot_hash)``，同内容第二次返回
  200 + ``created=false`` 且 revise 行数不变；
* 详情里的 ``file_digest`` 与 MinIO 中的字节一致；
* 篡改 MinIO 里的 blob 后，读取 revision 必须报完整性错误（不返回"看起来能用"）；
* 恢复只写 Draft，历史 revision 行的 snapshot_hash 与 created_at 前后一致。
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, cast

import pymysql
import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.api.v3.config import EnterpriseSettings
from app.api.v3.deps import EnterpriseContext, Identity, get_context, get_identity
from app.api.v3.designs import register_design_routes
from app.api.v3.execution import register_execution_routes
from app.design.binding import BindingStore, RunBindingService, RunDesignBinding
from app.design.service import DesignService
from app.design.store import DesignStore
from app.errors import ChipDesignError
from app.models.artifacts import ArtifactRef
from app.scheduling.commands import JobCommandPolicy
from app.scheduling.design_jobs import verify_job_binding
from app.scheduling.queue import JobQueue
from app.security.authorization import (
    AuditEvent,
    AuthorizationService,
    WorkspaceVisibility,
)
from app.security.identity import Principal, PrincipalKind, RoleBinding
from app.security.scope import ResourceScope, Role
from app.storage.backend import ArtifactRemoteBackend
from tests.support.mysql_env import OpenTestStorage, open_test_storage

pytestmark = pytest.mark.storage_docker

ACTOR = "user:it-design-api"
ENTRY = "module fifo(input clk); endmodule\n"
UPDATED = "module fifo(input clk, input rst); endmodule\n"
COMMANDS = JobCommandPolicy({"fifo_sim": {"design": "fifo"}})


class _Directory:
    def __init__(self, binding: RoleBinding) -> None:
        self._binding = binding
        self.events: list[AuditEvent] = []

    def bindings_for(self, subject: str) -> tuple[RoleBinding, ...]:
        return (self._binding,) if subject == ACTOR else ()

    def workspace_visibility(self, scope: ResourceScope) -> WorkspaceVisibility | None:
        return WorkspaceVisibility.PRIVATE

    def scope_exists(self, scope: ResourceScope) -> bool:
        return True

    def record_audit(self, event: AuditEvent) -> None:
        self.events.append(event)


class _Spaces:
    def __init__(self, scope: ResourceScope) -> None:
        self.scope = scope

    def resolve_workspace(self, tenant: str, project: str, workspace: str) -> ResourceScope:
        return self.scope


@contextmanager
def _client(opened: OpenTestStorage, scope: ResourceScope) -> Iterator[TestClient]:
    binding = RoleBinding(scope=scope, role=Role.DEVELOPER)
    directory = _Directory(binding)
    principal = Principal(
        subject=ACTOR, kind=PrincipalKind.USER, issuer="https://idp", bindings=(binding,)
    )
    context = EnterpriseContext(
        settings=EnterpriseSettings(),
        database=opened.platform,
        directory=cast(Any, directory),
        spaces=cast(Any, _Spaces(scope)),
        sessions=cast(Any, None),
        authz=AuthorizationService(directory),
        tokens=cast(Any, None),
        artifacts=opened.store,
        legacy=cast(Any, None),
        oidc=None,
        local_tokens=cast(Any, None),
    )
    store = DesignStore(opened.platform)
    app = FastAPI()
    register_design_routes(app, store=store, service=DesignService(store, opened.store))
    register_execution_routes(
        app, database=opened.platform, settings=context.settings,
        artifacts=opened.store, commands=COMMANDS,
    )

    @app.exception_handler(ChipDesignError)
    async def _on_error(_: Any, exc: ChipDesignError) -> JSONResponse:
        return JSONResponse(status_code=exc.http_status, content=exc.public_dict())

    app.dependency_overrides[get_context] = lambda: context
    app.dependency_overrides[get_identity] = lambda: Identity(principal=principal, via="session")
    with TestClient(app) as client:
        yield client


def _scope() -> ResourceScope:
    return ResourceScope.workspace_scope(
        f"it-api-{uuid.uuid4().hex[:8]}", "chip", f"w-{uuid.uuid4().hex[:8]}", ACTOR
    )


def _purge(opened: OpenTestStorage, design_id: str) -> None:
    """删掉本用例写入的全部行，含派生文件索引。

    ``platform_design_files`` 是 revision 的派生投影，删 revision 不会级联，
    漏删就会给 test 库留孤儿索引行。
    """

    with opened.platform.transaction() as conn:
        opened.platform.execute(
            conn, "DELETE FROM platform_run_design_bindings WHERE design_id = %s", (design_id,)
        )
        opened.platform.execute(
            conn, "DELETE FROM platform_design_files WHERE design_id = %s", (design_id,)
        )
        opened.platform.execute(
            conn, "DELETE FROM platform_design_revisions WHERE design_id = %s", (design_id,)
        )
        opened.platform.execute(conn, "DELETE FROM platform_designs WHERE design_id = %s", (design_id,))


def _body(design_id: str, text: str = ENTRY) -> dict[str, Any]:
    return {
        "schema": 3,
        "design_id": design_id,
        "top_module": "fifo",
        "entry_file": "rtl/fifo.sv",
        "files": [{"path": "rtl/fifo.sv", "text": text}],
        "include_dirs": ["."],
        "parameters": {"DATA_WIDTH": 8, "DEPTH": 16},
        "design_configuration": {"verification_package": "legacy"},
    }


def _base(scope: ResourceScope) -> str:
    return f"/api/v3/workspaces/{scope.tenant}/chip/{scope.workspace}/designs"


def _create(client: TestClient, scope: ResourceScope) -> str:
    response = client.post(_base(scope), json={"design_key": "fifo", "top_module": "fifo"})
    assert response.status_code == 201, response.text
    return str(response.json()["design_id"])


def _save(
    client: TestClient, scope: ResourceScope, design_id: str, text: str, version: int
) -> dict[str, Any]:
    response = client.put(
        f"{_base(scope)}/{design_id}/draft",
        json=_body(design_id, text),
        headers={"If-Match": str(version)},
    )
    assert response.status_code == 200, response.text
    return cast(dict[str, Any], response.json())


def _revision_rows(opened: OpenTestStorage, design_id: str) -> list[dict[str, Any]]:
    with opened.platform.connection() as conn:
        rows = opened.platform.fetch_all(
            conn,
            "SELECT design_revision_id, seq, snapshot_hash, files_digest, message, created_at "
            " FROM platform_design_revisions WHERE design_id = %s ORDER BY seq",
            (design_id,),
        )
    return [dict(row) for row in rows]


def test_draft_save_is_real_cas_and_commit_is_idempotent(tmp_path) -> None:
    opened = open_test_storage(tmp_path / "artifacts")
    scope = _scope()
    design_id = ""
    try:
        with _client(opened, scope) as client:
            design_id = _create(client, scope)
            assert client.get(f"{_base(scope)}/{design_id}").json()["head_seq"] == 0

            saved = _save(client, scope, design_id, ENTRY, 0)
            assert saved["version"] == 1

            stale = client.put(
                f"{_base(scope)}/{design_id}/draft",
                json=_body(design_id, UPDATED),
                headers={"If-Match": "0"},
            )
            assert stale.status_code == 409
            # 真实行没被覆盖：仍是从磁盘回读到的第一版正文。
            current = client.get(f"{_base(scope)}/{design_id}/draft").json()
            assert current["version"] == 1
            assert current["draft"]["files"][0]["text"] == ENTRY

            first = client.post(
                f"{_base(scope)}/{design_id}/revisions",
                json={"expected_draft_version": 1, "message": "init"},
            )
            assert first.status_code == 201, first.text
            assert first.json()["created"] is True
            assert _revision_rows(opened, design_id)[0]["seq"] == 1

            again = client.post(
                f"{_base(scope)}/{design_id}/revisions", json={"expected_draft_version": 2}
            )
            assert again.status_code == 200, again.text
            assert again.json()["created"] is False
            assert again.json()["design_revision_id"] == first.json()["design_revision_id"]
            assert len(_revision_rows(opened, design_id)) == 1

            detail = client.get(f"{_base(scope)}/{design_id}").json()
            assert detail["head"]["seq"] == 1
            assert detail["head"]["snapshot_hash"] == first.json()["snapshot_hash"]
    finally:
        if design_id:
            _purge(opened, design_id)


def test_revision_detail_matches_bytes_and_restore_keeps_history(tmp_path) -> None:
    opened = open_test_storage(tmp_path / "artifacts")
    scope = _scope()
    design_id = ""
    try:
        with _client(opened, scope) as client:
            design_id = _create(client, scope)
            _save(client, scope, design_id, ENTRY, 0)
            first = client.post(
                f"{_base(scope)}/{design_id}/revisions", json={"expected_draft_version": 1}
            ).json()

            detail = client.get(
                f"{_base(scope)}/{design_id}/revisions/{first['design_revision_id']}"
            )
            assert detail.status_code == 200, detail.text
            body = detail.json()
            entry = body["files"][0]
            assert entry["path"] == "rtl/fifo.sv"
            assert entry["size_bytes"] == len(ENTRY.encode("utf-8"))
            assert entry["file_digest"].startswith("sha256:")
            assert body["compile_order"] == ["rtl/fifo.sv"]
            assert body["parameters"] == {"DATA_WIDTH": 8, "DEPTH": 16}

            # 再走一个 revision，然后恢复第一版：只写 Draft，历史零变更。
            version = _save(client, scope, design_id, UPDATED, 2)["version"]
            client.post(
                f"{_base(scope)}/{design_id}/revisions",
                json={"expected_draft_version": version},
            )
            before = _revision_rows(opened, design_id)

            version = client.get(f"{_base(scope)}/{design_id}/draft").json()["version"]
            restored = client.post(
                f"{_base(scope)}/{design_id}/revisions/{first['design_revision_id']}/restore",
                json={"expected_draft_version": version},
            )
            assert restored.status_code == 200, restored.text
            assert restored.json()["draft"]["files"][0]["text"] == ENTRY
            assert restored.json()["version"] == version + 1
            assert _revision_rows(opened, design_id) == before

            listed = client.get(f"{_base(scope)}/{design_id}/revisions").json()
            assert [item["seq"] for item in listed["items"]] == [2, 1]
            assert listed["total"] == 2
    finally:
        if design_id:
            _purge(opened, design_id)


def test_tampered_blob_fails_closed_through_the_route(tmp_path) -> None:
    opened = open_test_storage(tmp_path / "artifacts")
    scope = _scope()
    design_id = ""
    tampered: tuple[ArtifactRemoteBackend, ArtifactRef, bytes] | None = None
    try:
        with _client(opened, scope) as client:
            design_id = _create(client, scope)
            _save(client, scope, design_id, ENTRY, 0)
            committed = client.post(
                f"{_base(scope)}/{design_id}/revisions", json={"expected_draft_version": 1}
            ).json()
            revision_id = committed["design_revision_id"]

            # 找出该 revision 的 manifest 与实际文件 Artifact，改坏 MinIO 里的字节。
            store = DesignStore(opened.platform)
            revision = store.get_revision(scope=scope, revision_id=revision_id)
            assert revision is not None
            manifest = json.loads(opened.store.read_text(revision.manifest_ref))
            artifact = ArtifactRef.model_validate(manifest["files"][0]["artifact"])
            backend = opened.store.backend
            assert backend is not None
            # 篡改前留住权威字节：MinIO 没有删除通道，测试结束时必须写回，
            # 否则每跑一次就给 test 桶留一个永久 checksum 不匹配的对象。
            original = opened.store.read_bytes(artifact)
            opened.store.path_of(artifact).unlink()
            backend.put(
                artifact.relative_path,
                b"module fifo; tampered endmodule\n",
                media_type="text/x-systemverilog",
            )
            tampered = (backend, artifact, original)

            broken = client.get(f"{_base(scope)}/{design_id}/revisions/{revision_id}")
            # 权威字节被篡改是服务端证据失效（5xx），既不是降级 200 也不是客户端的 4xx。
            assert broken.status_code == 500, broken.text
            assert broken.json()["code"] == "ARTIFACT_INTEGRITY_ERROR"
            assert "checksum" in broken.json()["message"]
    finally:
        if tampered is not None:
            backend, artifact, original = tampered
            backend.put(artifact.relative_path, original, media_type=artifact.media_type)
        if design_id:
            _purge(opened, design_id)


def _commit(
    client: TestClient, scope: ResourceScope, design_id: str, *, text: str, version: int
) -> str:
    saved = _save(client, scope, design_id, text, version)
    response = client.post(
        f"{_base(scope)}/{design_id}/revisions",
        json={"expected_draft_version": saved["version"]},
    )
    assert response.status_code == 201, response.text
    return str(response.json()["design_revision_id"])


def _jobs_url(scope: ResourceScope) -> str:
    return _base(scope).removesuffix("/designs") + "/jobs"


def _purge_jobs(opened: OpenTestStorage, scope: ResourceScope) -> None:
    with opened.platform.transaction() as conn:
        opened.platform.execute(
            conn, "DELETE FROM platform_run_events WHERE scope_key = %s", (scope.scope_key,)
        )
        opened.platform.execute(
            conn, "DELETE FROM platform_jobs WHERE scope_key = %s", (scope.scope_key,)
        )


def test_enterprise_jobs_require_scoped_revision_and_replay_same_binding(tmp_path) -> None:
    opened = open_test_storage(tmp_path / "artifacts")
    scope = _scope()
    foreign_scope = _scope()
    queue = JobQueue(opened.platform)
    bindings = BindingStore(opened.platform)
    service = RunBindingService(designs=DesignService(DesignStore(opened.platform), opened.store), bindings=bindings)
    design_id = ""
    params = {"command": "fifo_sim", "stage": "verify"}
    headers = {"Idempotency-Key": "p2b-idem"}
    try:
        with _client(opened, scope) as client:
            missing = client.post(_jobs_url(scope), json=params, headers=headers)
            assert (missing.status_code, missing.json()["code"]) == (409, "DESIGN_BINDING_REQUIRED")
            assert client.post(_jobs_url(scope), json=dict(params, design_revision_id="bad")).status_code == 422
            assert client.post(_jobs_url(scope), json=dict(params, design_binding={})).status_code == 422
            assert client.post(
                _jobs_url(scope), json=dict(params, design_revision_id=uuid.uuid4().hex), headers=headers,
            ).status_code == 404
            assert queue.list_for_scope(scope) == ()

            design_id = _create(client, scope)
            first = _commit(client, scope, design_id, text=ENTRY, version=0)
            request = dict(params, design_revision_id=first)
            with _client(opened, foreign_scope) as other:
                assert other.post(_jobs_url(foreign_scope), json=request).status_code == 404
            assert queue.list_for_scope(foreign_scope) == ()

            accepted = client.post(_jobs_url(scope), json=request, headers=headers)
            assert accepted.status_code == 202, accepted.text
            assert accepted.json()["created"] is True
            job_id = accepted.json()["job"]["job_id"]
            job = queue.get(job_id, scope=scope)
            assert job is not None
            binding = bindings.get(run_id=job_id, scope=scope)
            assert binding is not None
            assert job.request["design_binding"] == binding.reference().payload()
            assert set(job.request["design_binding"]) == {
                "design_revision_id", "snapshot_hash", "binding_checksum",
            }

            second = _commit(client, scope, design_id, text=UPDATED, version=2)
            assert second != first
            assert client.get(f"{_base(scope)}/{design_id}").json()["head_revision_id"] == second
            replay = client.post(_jobs_url(scope), json=request, headers=headers)
            assert replay.status_code == 202, replay.text
            assert replay.json()["created"] is False
            assert replay.json()["job"]["job_id"] == job_id
            changed = client.post(
                _jobs_url(scope), json=dict(params, design_revision_id=second), headers=headers,
            )
            assert changed.status_code == 409, changed.text
            assert len(queue.list_for_scope(scope)) == 1
            assert len(bindings.get_by_revision(scope=scope, design_revision_id=first)) == 1
            assert not bindings.get_by_revision(scope=scope, design_revision_id=second)
            verified = verify_job_binding(
                job, approved=COMMANDS.approved_payload("fifo_sim", stage="verify", params={}), bindings=service,
            )
            assert verified.snapshot.revision.design_revision_id == first
            assert verified.snapshot.body.files[0].text == ENTRY
    finally:
        _purge_jobs(opened, scope)
        if design_id:
            _purge(opened, design_id)


def test_binding_write_failure_rolls_back_real_job_transaction(tmp_path, monkeypatch) -> None:
    opened = open_test_storage(tmp_path / "artifacts")
    scope = _scope()
    design_id = ""
    writes: list[str] = []

    def fail_binding(_store: BindingStore, conn: Any, binding: RunDesignBinding) -> None:
        row = opened.platform.fetch_one(
            conn, "SELECT job_id FROM platform_jobs WHERE job_id = %s", (binding.run_id,),
        )
        assert row is not None and row["job_id"] == binding.run_id
        writes.append(binding.run_id)
        raise pymysql.IntegrityError(1062, "P2-B 绑定写入故障注入")

    try:
        with _client(opened, scope) as client:
            design_id = _create(client, scope)
            revision = _commit(client, scope, design_id, text=ENTRY, version=0)
            monkeypatch.setattr(BindingStore, "insert_in_transaction", fail_binding)
            response = client.post(
                _jobs_url(scope),
                json={"command": "fifo_sim", "stage": "verify", "design_revision_id": revision},
                headers={"Idempotency-Key": "p2b-rollback"},
            )
            assert response.status_code == 503, response.text
            assert response.json()["code"] == "STORAGE_BACKEND_ERROR"
            assert len(writes) == 1
            assert JobQueue(opened.platform).get(writes[0], scope=scope) is None
            assert BindingStore(opened.platform).get(run_id=writes[0], scope=scope) is None
    finally:
        _purge_jobs(opened, scope)
        if design_id:
            _purge(opened, design_id)
