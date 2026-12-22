"""ORFS 提交/轮询 v3 路由：授权、CSRF、作用域隔离、降级与入队语义。

复用 :mod:`test_orfs_manager` 的假库/假执行器；这里只验 controller 层：

* 未配置 manager → 503（降级为"未配置"，绝不假装已接受提交）；
* 角色不足 → 403（``CREATE_RUN`` 需 DEVELOPER）；
* 提交成功即 202 + ``pending``，不等 flow；
* 读回严格按 scope 隔离，跨作用域 404；
* 入参越界（利用率/空 RTL）在入口挡住。
"""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from types import SimpleNamespace
from typing import Any, cast

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from test_orfs_manager import FakeArtifacts, FakeDatabase, FakeRunner, orfs_report

from app.api.v3.config import EnterpriseSettings
from app.api.v3.deps import (
    EnterpriseContext,
    Identity,
    get_context,
    get_identity,
)
from app.api.v3.implementation import register_implementation_routes
from app.errors import ChipDesignError
from app.persistence.orfs_run_store import OrfsRunStore
from app.security.authorization import (
    Action,
    AuditEvent,
    AuthorizationService,
    WorkspaceVisibility,
)
from app.security.identity import Principal, PrincipalKind, RoleBinding
from app.security.scope import ResourceScope, Role
from app.tools.eda.builtin_flows import ASIC_ORFS_FLOW
from app.tools.eda.orfs_manager import OrfsRunManager

ACTOR = "user:alice"
BASE = "/api/v3/implementation/orfs-runs"


def _scope() -> ResourceScope:
    return ResourceScope.workspace_scope("acme", "chip", "main", ACTOR)


class _Directory:
    def __init__(self) -> None:
        self.events: list[AuditEvent] = []

    def bindings_for(self, subject: str) -> tuple[RoleBinding, ...]:
        return (RoleBinding(scope=_scope(), role=Role.DEVELOPER),) if subject == ACTOR else ()

    def workspace_visibility(self, scope: ResourceScope) -> WorkspaceVisibility | None:
        return WorkspaceVisibility.PRIVATE if scope == _scope() else None

    def scope_exists(self, scope: ResourceScope) -> bool:
        return scope == _scope()

    def record_audit(self, event: AuditEvent) -> None:
        self.events.append(event)


class _Spaces:
    def resolve_workspace(self, tenant: str, project: str, workspace: str) -> ResourceScope:
        assert (tenant, project, workspace) == ("acme", "chip", "main")
        return _scope()


def _payload(**over: Any) -> dict[str, Any]:  # noqa: ANN401
    body: dict[str, Any] = {
        "tenant": "acme", "project": "chip", "workspace": "main",
        "design_id": "d" * 32, "revision_id": "r" * 32, "top": "fifo",
        "rtl_path": "rtl/fifo.sv",
    }
    body.update(over)
    return body


@contextmanager
def _client(
    *, role: Role = Role.DEVELOPER, with_manager: bool = True,
    report: Any = None, rtl_source: str = "module fifo; endmodule",  # noqa: ANN401
) -> Iterator[tuple[TestClient, OrfsRunManager | None, FakeDatabase | None, _Directory]]:
    binding = RoleBinding(scope=_scope(), role=role)
    principal = Principal(
        subject=ACTOR, kind=PrincipalKind.USER, issuer="https://idp", bindings=(binding,)
    )
    directory = _Directory()
    db = FakeDatabase() if with_manager else None
    artifacts = FakeArtifacts() if with_manager else None
    context = EnterpriseContext(
        settings=EnterpriseSettings(),
        database=cast(Any, db),
        directory=cast(Any, directory),
        spaces=cast(Any, _Spaces()),
        sessions=cast(Any, None),
        authz=AuthorizationService(directory),
        tokens=cast(Any, None),
        artifacts=cast(Any, artifacts),
        legacy=cast(Any, None),
        oidc=None,
        local_tokens=cast(Any, None),
    )
    app = FastAPI()
    # 不传 context：路由照常注册，但控制器不装配真 manager；测试手工塞假 manager 到 state。
    source = SimpleNamespace(top_module="fifo", files=(SimpleNamespace(
        path="rtl/fifo.sv", role="source", artifact=object(),
    ),))
    assets = SimpleNamespace(
        read=lambda **_: object(),
        documents=lambda _snapshot: (source, None),
        objects=SimpleNamespace(read_ref=lambda _ref: rtl_source),
    )
    register_implementation_routes(app, assets=cast(Any, assets))
    manager: OrfsRunManager | None = None
    if with_manager and db is not None and artifacts is not None:
        manager = OrfsRunManager(
            store=OrfsRunStore(db),
            artifacts=cast(Any, artifacts),
            runner_factory=lambda: FakeRunner(report=report or orfs_report("OK")),
            autostart=False,
        )
        app.state.orfs_run_manager = manager

    @app.exception_handler(ChipDesignError)
    async def _on_error(_: Any, exc: ChipDesignError) -> JSONResponse:  # noqa: ANN401
        return JSONResponse(status_code=exc.http_status, content=exc.public_dict())

    app.dependency_overrides[get_context] = lambda: context
    app.dependency_overrides[get_identity] = lambda: Identity(principal=principal, via="local")
    with TestClient(app) as client:
        yield client, manager, db, directory


# ---------------------------------------------------------------------------
# 降级 / 授权
# ---------------------------------------------------------------------------


class TestGating:
    def test_scope_resolves_orfs_for_new_and_existing_projects(self, monkeypatch) -> None:
        path = "/api/v3/workspaces/acme/chip/main/implementation/run-setup"
        with _client(role=Role.VIEWER) as (client, _, _, _):
            for saved, source in ((None, "compatibility"), (ASIC_ORFS_FLOW.flow_id, "project")):
                monkeypatch.setattr(
                    "app.api.v3.implementation.project_default",
                    lambda db, scope, current=saved: current if scope == _scope() else None,
                )
                response = client.get(path)
                assert response.status_code == 200
                assert response.json() == {
                    "flow_id": ASIC_ORFS_FLOW.flow_id, "version": ASIC_ORFS_FLOW.version,
                    "source": source, "form": "orfs", "available": True,
                }

    def test_missing_manager_is_503_not_fake_accepted(self) -> None:
        with _client(with_manager=False) as (client, _, _, _):
            resp = client.post(BASE, json=_payload())
            assert resp.status_code == 503
            assert "未配置" in resp.text

    def test_viewer_cannot_submit(self) -> None:
        with _client(role=Role.VIEWER) as (client, _, db, _):
            resp = client.post(BASE, json=_payload())
            assert resp.status_code == 403
            assert db.rows == {}

    def test_viewer_can_read_but_not_write(self) -> None:
        # READ 只需 VIEWER；写入需 DEVELOPER。VIEWER 能列表，不能提交。
        with _client(role=Role.VIEWER) as (client, _, _, _):
            assert client.get(f"{BASE}?tenant=acme&project=chip&workspace=main").status_code == 200
            assert client.post(BASE, json=_payload()).status_code == 403


# ---------------------------------------------------------------------------
# 提交
# ---------------------------------------------------------------------------


class TestSubmitEndpoint:
    def test_records_run_override_with_pinned_flow_version(self) -> None:
        with _client() as (client, _, db, _):
            version = ASIC_ORFS_FLOW.version
            stale = client.post(BASE, json=_payload(flow_version=version + 1))
            assert stale.status_code == 409
            assert not db.rows
            response = client.post(BASE, json=_payload(flow_version=version, clock_period_ns=27, core_utilization=38))
            assert response.status_code == 202
            actual = response.json()["configuration"]
            assert actual == {"flow_id": "asic-orfs", "flow_version": version, "rtl_path": "rtl/fifo.sv",
                              "clock_port": "clk", "clock_period_ns": 27, "core_utilization": 38}
            runs = client.get(f"{BASE}?tenant=acme&project=chip&workspace=main").json()["runs"]
            assert runs[0]["configuration"] == actual

    def test_returns_202_pending(self) -> None:
        with _client() as (client, _, db, directory):
            resp = client.post(BASE, json=_payload())
            assert resp.status_code == 202
            body = resp.json()
            assert body["status"] == "pending"
            assert body["report"] is None
            assert len(body["run_id"]) == 32
            assert db.rows[body["run_id"]]["status"] == "pending"
            # 审计应记录 CREATE_RUN 授权
            assert any(e.action is Action.CREATE_RUN for e in directory.events)

    def test_rejects_bad_utilization(self) -> None:
        with _client() as (client, _, _, _):
            assert client.post(BASE, json=_payload(core_utilization=96)).status_code == 422
            assert client.post(BASE, json=_payload(core_utilization=0)).status_code == 422

    def test_rejects_empty_rtl(self) -> None:
        with _client(rtl_source="") as (client, _, _, _):
            assert client.post(BASE, json=_payload()).status_code == 409

    def test_rejects_unknown_field(self) -> None:
        with _client() as (client, _, _, _):
            assert client.post(BASE, json=_payload(surprise=1)).status_code == 422


# ---------------------------------------------------------------------------
# 轮询
# ---------------------------------------------------------------------------


class TestReadEndpoints:
    def _submit(self, client: TestClient) -> str:
        resp = client.post(BASE, json=_payload())
        assert resp.status_code == 202
        return resp.json()["run_id"]

    def test_get_one_returns_pending(self) -> None:
        with _client() as (client, _, _, _):
            run_id = self._submit(client)
            resp = client.get(f"{BASE}/{run_id}?tenant=acme&project=chip&workspace=main")
            assert resp.status_code == 200
            assert resp.json()["status"] == "pending"

    def test_get_succeeded_exposes_report_with_false_flags(self) -> None:
        # 提交后排空：runner 返回 OK → succeeded，report.signoff/simulation_pass 必须为 False
        with _client(report=orfs_report("OK")) as (client, manager, _, _):
            assert manager is not None
            run_id = self._submit(client)
            manager.drain(limit=1)
            resp = client.get(f"{BASE}/{run_id}?tenant=acme&project=chip&workspace=main")
            assert resp.status_code == 200
            body = resp.json()
            assert body["status"] == "succeeded"
            assert body["report"]["signoff"] is False
            assert body["report"]["simulation_pass"] is False

    def test_get_missing_is_404(self) -> None:
        with _client() as (client, _, _, _):
            resp = client.get(f"{BASE}/{'f' * 32}?tenant=acme&project=chip&workspace=main")
            assert resp.status_code == 404

    def test_list_returns_recent(self) -> None:
        with _client() as (client, _, _, _):
            self._submit(client)
            resp = client.get(f"{BASE}?tenant=acme&project=chip&workspace=main")
            assert resp.status_code == 200
            body = resp.json()
            assert body["total"] >= 1

    def test_list_clamps_limit(self) -> None:
        with _client() as (client, _, _, _):
            assert client.get(f"{BASE}?tenant=acme&project=chip&workspace=main&limit=9999").status_code == 422

    def test_download_orfs_artifact_returns_bytes_and_headers(self) -> None:
        from app.models.artifacts import ArtifactRef
        from app.models.enums import ArtifactKind
        from app.storage.artifact_store import sha256_of
        from app.tools.eda.orfs import OrfsPPA, OrfsReport

        def_bytes = b"VERSION 5.8 ;\nDESIGN fifo ;\nDIEAREA ( 0 0 ) ( 10000 10000 ) ;\nEND DESIGN\n"
        run_id_str = "run-20261209T070000Z-def"
        ref = ArtifactRef(
            run_id=run_id_str,
            name="6_final.def",
            version=1,
            filename="6_final.def",
            checksum=sha256_of(def_bytes),
            size_bytes=len(def_bytes),
            media_type="text/plain",
            kind=ArtifactKind.BACKEND,
        )
        report = OrfsReport(
            status="OK",
            run_id=run_id_str,
            platform="sky130hd",
            design="fifo",
            isolation="docker",
            ppa=OrfsPPA(instance_area_um2=6795.27, stdcell_count=582),
            artifacts={"6_final.def": ref},
        )
        with _client(report=report) as (client, manager, _, _):
            assert manager is not None
            # Put the artifact bytes into FakeArtifacts
            cast(FakeArtifacts, manager._artifacts).blobs[f"{run_id_str}/6_final.def"] = def_bytes
            run_id = self._submit(client)
            manager.drain(limit=1)
            resp = client.get(f"{BASE}/{run_id}/artifacts/6_final.def?tenant=acme&project=chip&workspace=main")
            assert resp.status_code == 200
            assert resp.content == def_bytes
            assert resp.headers["X-Artifact-Checksum"] == ref.checksum
            assert resp.headers["X-Artifact-Version"] == "1"

    def test_download_orfs_artifact_rejects_invalid_name_and_missing(self) -> None:
        with _client(report=orfs_report("OK")) as (client, manager, _, _):
            assert manager is not None
            run_id = self._submit(client)
            manager.drain(limit=1)
            assert client.get(
                f"{BASE}/{run_id}/artifacts/..secret?tenant=acme&project=chip&workspace=main"
            ).status_code == 422
            assert client.get(
                f"{BASE}/{run_id}/artifacts/missing.def?tenant=acme&project=chip&workspace=main"
            ).status_code == 404

