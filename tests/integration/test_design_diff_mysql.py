"""Revision Diff v3 的真实存储集成（阶段十三 P1-B）。

与 ``tests/unit/test_revision_diff_api_v3.py`` 的分工：那边用内存替身验证 diff 口径，
这里让 **真实** ``DesignStore`` + ``DesignService`` + MySQL + MinIO 走完整 HTTP：

* 两次真实提交之间给出统一 diff，重复请求的 ``diff_digest`` 稳定；
* 同一 revision 自比 → ``identical=true`` 且不带差异段；
* 篡改 MinIO 里的文件 blob 后，diff 必须 500 报完整性错误，而不是给出"看起来能用"的差异。
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, cast

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.api.v3.config import EnterpriseSettings
from app.api.v3.deps import EnterpriseContext, Identity, get_context, get_identity
from app.api.v3.designs import register_design_routes
from app.api.v3.diffs import register_diff_routes
from app.design.binding import BindingStore
from app.design.service import DesignService
from app.design.store import DesignStore
from app.errors import ChipDesignError
from app.models.artifacts import ArtifactRef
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

ACTOR = "user:it-design-diff"
ENTRY = "module fifo(input clk);\nendmodule\n"
UPDATED = "module fifo(input clk, input rst);\nendmodule\n"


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
    service = DesignService(store, opened.store)
    app = FastAPI()
    register_design_routes(app, store=store, service=service)
    register_diff_routes(
        app,
        store=store,
        service=service,
        bindings=BindingStore(opened.platform),
        artifacts=opened.store,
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
        f"it-diff-{uuid.uuid4().hex[:8]}", "chip", f"w-{uuid.uuid4().hex[:8]}", ACTOR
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


def _body(design_id: str, text: str) -> dict[str, Any]:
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


def _save(client: TestClient, scope: ResourceScope, design_id: str, text: str, version: int) -> int:
    response = client.put(
        f"{_base(scope)}/{design_id}/draft",
        json=_body(design_id, text),
        headers={"If-Match": str(version)},
    )
    assert response.status_code == 200, response.text
    return int(response.json()["version"])


def _commit(
    client: TestClient, scope: ResourceScope, design_id: str, expected_draft_version: int
) -> dict[str, Any]:
    response = client.post(
        f"{_base(scope)}/{design_id}/revisions",
        json={"expected_draft_version": expected_draft_version},
    )
    assert response.status_code in (200, 201), response.text
    return cast(dict[str, Any], response.json())


def _diff(
    client: TestClient, scope: ResourceScope, design_id: str, left: str, right: str
) -> dict[str, Any]:
    response = client.get(f"{_base(scope)}/{design_id}/revisions/{left}/diff/{right}")
    assert response.status_code == 200, response.text
    return cast(dict[str, Any], response.json())


def _draft_version(client: TestClient, scope: ResourceScope, design_id: str) -> int:
    response = client.get(f"{_base(scope)}/{design_id}/draft")
    assert response.status_code == 200, response.text
    return int(response.json()["version"])


def _two_revisions(
    client: TestClient, scope: ResourceScope
) -> tuple[str, dict[str, Any], dict[str, Any]]:
    design_id = _create(client, scope)
    version = _save(client, scope, design_id, ENTRY, 0)
    first = _commit(client, scope, design_id, version)
    # 提交只推进 head：草稿正文不变，版本号因 CAS 推进 +1。
    version = _save(client, scope, design_id, UPDATED, _draft_version(client, scope, design_id))
    second = _commit(client, scope, design_id, version)
    return design_id, first, second


def test_revision_diff_between_two_commits_is_stable(tmp_path) -> None:
    opened = open_test_storage(tmp_path / "artifacts")
    scope = _scope()
    design_id = ""
    try:
        with _client(opened, scope) as client:
            design_id, first, second = _two_revisions(client, scope)
            payload = _diff(
                client,
                scope,
                design_id,
                str(first["design_revision_id"]),
                str(second["design_revision_id"]),
            )
            assert payload["schema_version"] == 1
            assert payload["identical"] is False
            assert payload["hashes"] == {
                "snapshot_equal": False,
                "files_digest_equal": False,
                "design_config_equal": True,
            }
            assert payload["files"]["added"] == [] and payload["files"]["removed"] == []
            modified = payload["files"]["modified"]
            assert [item["path"] for item in modified] == ["rtl/fifo.sv"]
            hunks = modified[0]["hunks"]
            assert hunks and hunks[0].startswith("@@")
            assert "-module fifo(input clk);" in hunks
            assert "+module fifo(input clk, input rst);" in hunks
            assert modified[0]["size_a"] == len(ENTRY.encode("utf-8"))
            assert modified[0]["size_b"] == len(UPDATED.encode("utf-8"))
            # 没有登记 declared_ports：结构来源如实标 unknown，不用正则反推。
            assert payload["structure"]["source"] == "unknown"
            assert payload["structure"]["ports"]["added"] == []
            assert payload["structure"]["hierarchy"]["unverified"] is True
            assert payload["diff_digest"].startswith("sha256:")

            again = _diff(
                client,
                scope,
                design_id,
                str(first["design_revision_id"]),
                str(second["design_revision_id"]),
            )
            assert again["diff_digest"] == payload["diff_digest"]
    finally:
        if design_id:
            _purge(opened, design_id)


def test_same_revision_reports_identical_without_segments(tmp_path) -> None:
    opened = open_test_storage(tmp_path / "artifacts")
    scope = _scope()
    design_id = ""
    try:
        with _client(opened, scope) as client:
            design_id = _create(client, scope)
            version = _save(client, scope, design_id, ENTRY, 0)
            revision = str(_commit(client, scope, design_id, version)["design_revision_id"])

            payload = _diff(client, scope, design_id, revision, revision)
            assert payload["identical"] is True
            assert payload["hashes"]["snapshot_equal"] is True
            assert payload["files"] == {
                "added": [],
                "removed": [],
                "modified": [],
                "truncated": False,
            }
            assert payload["constraints"] == {"added": [], "removed": [], "changed": []}
            assert payload["design_configuration"]["changed"] == []
    finally:
        if design_id:
            _purge(opened, design_id)


def test_tampered_blob_fails_the_diff_closed(tmp_path) -> None:
    opened = open_test_storage(tmp_path / "artifacts")
    scope = _scope()
    design_id = ""
    tampered: tuple[ArtifactRemoteBackend, ArtifactRef, bytes] | None = None
    try:
        with _client(opened, scope) as client:
            design_id, first, second = _two_revisions(client, scope)
            store = DesignStore(opened.platform)
            head = store.head(scope=scope, design_id=design_id)
            assert head is not None
            manifest = json.loads(opened.store.read_text(head.manifest_ref))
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

            broken = client.get(
                f"{_base(scope)}/{design_id}/revisions/"
                f"{first['design_revision_id']}/diff/{second['design_revision_id']}"
            )
            # 权威字节被篡改是服务端证据失效（5xx），不能返回带噪声的"差异"。
            assert broken.status_code == 500, broken.text
            assert broken.json()["code"] == "ARTIFACT_INTEGRITY_ERROR"
    finally:
        if tampered is not None:
            backend, artifact, original = tampered
            backend.put(artifact.relative_path, original, media_type=artifact.media_type)
        if design_id:
            _purge(opened, design_id)
