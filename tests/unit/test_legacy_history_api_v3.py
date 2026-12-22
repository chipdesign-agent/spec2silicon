"""v3 原生旧历史读取：显式映射、固定版本与私有证据边界。"""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from typing import Any, cast
from unittest.mock import MagicMock, Mock
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.api.v3.app import create_v3_app
from app.api.v3.config import EnterpriseSettings
from app.api.v3.deps import EnterpriseContext, Identity, get_context, get_identity
from app.api.v3.legacy_history import ArchivedV2Read
from app.api.v3.legacy_runs import register_legacy_history_routes
from app.errors import ChipDesignError, ConfigurationError, ResourceNotFoundError
from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind
from app.models.run_record import RunRecord
from app.models.workflow_report_v2 import StageResultV2, WorkflowOptionsV2, WorkflowReportV2
from app.persistence.run_store import ArchivedV2Run
from app.security.auth_mode import AuthMode
from app.security.authorization import AuditEvent, AuthorizationService, WorkspaceVisibility
from app.security.identity import Principal, PrincipalKind, RoleBinding
from app.security.scope import ResourceScope, Role
from app.storage.artifact_store import ArtifactStore

ACTOR = "user:alice"
RUN_ID = "legacy-run-1"
SCOPE = ResourceScope.workspace_scope("acme", "chip", "main", ACTOR)
BASE = "/api/v3/workspaces/acme/chip/main/legacy-runs"
PRIVATE_STAGES = ("hidden", "mutation", "debug")


class _ConditionalBucket:
    """最小对象存储替身：具备统一证据要求的原子条件创建。

    企业 v3 运行时要求 ``minio+mysql``；纯本地 ``ArtifactStore`` 不满足
    :class:`~app.storage.unified_artifacts.ConditionalObjectStore`，装配期会 fail-closed。
    这里只提供装配所需的最小面，不冒充真实 MinIO。
    """

    name = "fake-conditional"

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def put_if_absent(self, key: str, data: bytes, *, media_type: str) -> bool:
        del media_type
        if key in self.objects:
            return False
        self.objects[key] = data
        return True

    def put(self, key: str, data: bytes, *, media_type: str) -> None:
        del media_type
        self.objects[key] = data

    def get(self, key: str) -> bytes:
        return self.objects[key]

    def exists(self, key: str) -> bool:
        return key in self.objects

    def list_prefix(self, prefix: str) -> list[tuple[str, int]]:
        return [
            (key, len(value)) for key, value in self.objects.items() if key.startswith(prefix)
        ]

    def probe(self) -> dict[str, Any]:
        return {"backend": self.name, "reachable": True}


@dataclass(frozen=True)
class HistoryFixture:
    store: ArtifactStore
    archive: ArchivedV2Run
    report_raw: bytes
    report_ref: ArtifactRef
    rtl_v1: ArtifactRef
    rtl_v2: ArtifactRef
    private_ref: ArtifactRef
    zip_ref: ArtifactRef
    zip_raw: bytes


class _Directory:
    def __init__(
        self,
        bindings: dict[str, tuple[RoleBinding, ...]],
        visibility: WorkspaceVisibility | None,
    ) -> None:
        self._bindings = bindings
        self.visibility = visibility
        self.events: list[AuditEvent] = []

    def bindings_for(self, subject: str) -> tuple[RoleBinding, ...]:
        return tuple(self._bindings.get(subject, ()))

    def workspace_visibility(self, scope: ResourceScope) -> WorkspaceVisibility | None:
        return self.visibility

    def scope_exists(self, scope: ResourceScope) -> bool:
        return True

    def record_audit(self, event: AuditEvent) -> None:
        self.events.append(event)


class _Spaces:
    def __init__(self, scope: ResourceScope) -> None:
        self.scope = scope

    def resolve_workspace(self, tenant: str, project: str, workspace: str) -> ResourceScope:
        if (tenant, project, workspace) != (
            self.scope.tenant,
            self.scope.project,
            self.scope.workspace,
        ):
            raise ResourceNotFoundError("工作区不存在")
        return self.scope


class _Archives:
    def __init__(self, items: dict[tuple[str, str], ArchivedV2Run]) -> None:
        self.items = items
        self.calls: list[tuple[ResourceScope, str]] = []

    def get(self, *, scope: ResourceScope, run_id: str) -> ArchivedV2Run | None:
        self.calls.append((scope, run_id))
        return self.items.get((scope.scope_key, run_id))


def _zip_bytes(raw: bytes, ref: ArtifactRef, *, package: str = "diagnostic") -> bytes:
    report_ref = ref.model_dump(mode="json")
    report_ref["uri"] = ref.uri
    manifest = json.dumps(
        {
            "run_id": ref.run_id,
            "design": "fifo",
            "hidden_tests_included": False,
            "signoff": False,
            "resumed_from": None,
            "package": package,
            "report_artifact": report_ref,
        },
        sort_keys=True,
    ).encode("utf-8")
    buffer = BytesIO()
    with ZipFile(buffer, "w", compression=ZIP_DEFLATED) as bundle:
        bundle.writestr("manifest.json", manifest)
        bundle.writestr("reports/workflow_report.json", raw)
    return buffer.getvalue()


def _fixture(root: Path, *, private: bool = False) -> HistoryFixture:
    store = ArtifactStore(root)
    request = store.put_json(
        run_id=RUN_ID,
        name="request",
        payload={"requirement": "private request text"},
        kind=ArtifactKind.REPORT,
        filename="request.json",
    )
    rtl_v1 = store.put_text(
        run_id=RUN_ID,
        name="rtl",
        text="module fifo; endmodule\n",
        kind=ArtifactKind.RTL,
        filename="fifo.sv",
    )
    rtl_v2 = store.put_text(
        run_id=RUN_ID,
        name="rtl",
        text="module fifo(input clk); endmodule\n",
        kind=ArtifactKind.RTL,
        filename="fifo-v2.sv",
    )
    private_ref = store.put_json(
        run_id=RUN_ID,
        name="private-evidence",
        payload={"secret": "must-not-leak"},
        kind=ArtifactKind.REPORT,
        filename="private.json",
    )
    stages: list[StageResultV2] = [
        StageResultV2(
            stage="lint",
            status="PASSED",
            rtl_checksum=rtl_v1.checksum,
            artifacts=(rtl_v1,),
        )
    ]
    if private:
        stages.extend(
            StageResultV2(
                stage=stage,
                status="FAILED",
                reason_code="PRIVATE_FIXTURE",
                artifacts=(private_ref,),
            )
            for stage in PRIVATE_STAGES
        )
    report = WorkflowReportV2(
        run_id=RUN_ID,
        design="fifo",
        status="BLOCKED",
        options=WorkflowOptionsV2(),
        request=request,
        rtl=rtl_v1,
        stages=tuple(stages),
    )
    report_raw = report.model_dump_json(indent=2).encode("utf-8")
    report_ref = store.put_bytes(
        run_id=RUN_ID,
        name="report",
        data=report_raw,
        kind=ArtifactKind.REPORT,
        media_type="application/json",
        filename="workflow_report.json",
    )
    zip_raw = _zip_bytes(report_raw, report_ref)
    zip_ref = store.put_bytes(
        run_id=RUN_ID,
        name="fifo_v2_export",
        data=zip_raw,
        kind=ArtifactKind.REPORT,
        media_type="application/zip",
        filename="fifo_v2_export.zip",
    )
    archive = ArchivedV2Run(
        RunRecord(
            run_id=RUN_ID,
            design="fifo",
            status="BLOCKED",
            request={"requirement": "private request text"},
            submitted_at=datetime(2026, 1, 1, tzinfo=UTC),
            report_ref=report_ref.model_dump(mode="json"),
            errors=(
                {
                    "code": "PRIVATE_FIXTURE",
                    "message": "private detail",
                    "stage": "hidden",
                    "context": {"visibility": "hidden"},
                },
            ),
        ),
        "verified_bound",
        False,
    )
    return HistoryFixture(
        store=store,
        archive=archive,
        report_raw=report_raw,
        report_ref=report_ref,
        rtl_v1=rtl_v1,
        rtl_v2=rtl_v2,
        private_ref=private_ref,
        zip_ref=zip_ref,
        zip_raw=zip_raw,
    )


@contextmanager
def _client(
    fixture: HistoryFixture,
    *,
    subject: str = ACTOR,
    role: Role | None = Role.DEVELOPER,
    visibility: WorkspaceVisibility | None = WorkspaceVisibility.SHARED,
    mapped: bool = True,
) -> Iterator[tuple[TestClient, _Directory, _Archives]]:
    bindings = () if role is None else (RoleBinding(scope=SCOPE, role=role),)
    directory = _Directory({subject: bindings}, visibility)
    principal = Principal(
        subject=subject,
        kind=PrincipalKind.USER,
        issuer="fixture",
        bindings=bindings,
    )
    archives = _Archives({(SCOPE.scope_key, RUN_ID): fixture.archive} if mapped else {})
    context = EnterpriseContext(
        settings=EnterpriseSettings(),
        database=cast(Any, None),
        directory=cast(Any, directory),
        spaces=cast(Any, _Spaces(SCOPE)),
        sessions=cast(Any, None),
        authz=AuthorizationService(directory),
        tokens=cast(Any, None),
        artifacts=fixture.store,
        legacy=cast(Any, None),
        oidc=None,
        local_tokens=cast(Any, None),
    )
    app = FastAPI()
    register_legacy_history_routes(
        app,
        archives=cast(Any, archives),
        archive_read=ArchivedV2Read(fixture.store),
    )

    @app.exception_handler(ChipDesignError)
    async def _on_error(_: Any, exc: ChipDesignError) -> JSONResponse:
        return JSONResponse(status_code=exc.http_status, content=exc.public_dict())

    app.dependency_overrides[get_context] = lambda: context
    app.dependency_overrides[get_identity] = lambda: Identity(principal=principal, via="session")
    with TestClient(app) as client:
        yield client, directory, archives


def test_native_history_reconciles_public_views_and_fixed_artifact_versions(tmp_path: Path) -> None:
    fixture = _fixture(tmp_path)
    with _client(fixture) as (client, _, archives):
        detail_response = client.get(f"{BASE}/{RUN_ID}")
        assert detail_response.status_code == 200, detail_response.text
        detail = detail_response.json()
        assert detail["run_id"] == RUN_ID
        assert detail["design"] == "fifo"
        assert detail["status"] == "BLOCKED"
        assert detail["artifact_count"] == 2
        assert detail["report"] is not None and "request" not in detail["report"]
        assert "checksum" not in detail["report"]["rtl"]
        assert "uri" not in detail["report"]["rtl"]
        assert all("uri" not in item and "checksum" not in item for item in detail["artifacts"])
        assert detail["errors"] == []

        report_response = client.get(f"{BASE}/{RUN_ID}/report")
        assert report_response.status_code == 200
        assert report_response.json() == detail["report"]

        artifacts_response = client.get(f"{BASE}/{RUN_ID}/artifacts")
        assert artifacts_response.status_code == 200
        artifacts = artifacts_response.json()
        assert artifacts["total"] == 2
        assert [item["name"] for item in artifacts["items"]] == ["rtl", "report"]

        for query in ("", "?version=1"):
            downloaded = client.get(f"{BASE}/{RUN_ID}/artifacts/rtl{query}")
            assert downloaded.status_code == 200
            assert downloaded.content == b"module fifo; endmodule\n"
            assert downloaded.headers["x-artifact-version"] == "1"
            assert downloaded.headers["x-artifact-checksum"] == fixture.rtl_v1.checksum
            assert downloaded.headers["etag"] == f'"{fixture.rtl_v1.checksum}"'

        assert client.get(f"{BASE}/{RUN_ID}/artifacts/rtl?version=2").status_code == 404
        report_download = client.get(f"{BASE}/{RUN_ID}/artifacts/report?version=1")
        assert report_download.status_code == 200
        assert report_download.content == fixture.report_raw
        assert client.get(f"{BASE}/{RUN_ID}/artifacts/not-public").status_code == 404

    assert archives.calls
    assert all(scope == SCOPE and run_id == RUN_ID for scope, run_id in archives.calls)


def test_native_export_returns_the_original_zip_bytes_and_package(tmp_path: Path) -> None:
    fixture = _fixture(tmp_path)
    with _client(fixture) as (client, _, _):
        exported = client.get(f"{BASE}/{RUN_ID}/export")
        assert exported.status_code == 200, exported.text
        assert exported.content == fixture.zip_raw
        assert exported.headers["content-type"] == "application/zip"
        assert exported.headers["x-export-package"] == "diagnostic"
        assert exported.headers["x-artifact-version"] == str(fixture.zip_ref.version)
        assert exported.headers["x-artifact-checksum"] == fixture.zip_ref.checksum

        fixed = client.get(f"{BASE}/{RUN_ID}/export?version={fixture.zip_ref.version}")
        assert fixed.status_code == 200
        assert fixed.content == fixture.zip_raw
        assert client.get(f"{BASE}/{RUN_ID}/export?version=2").status_code == 404


def test_private_stage_evidence_and_original_package_are_not_downloadable(tmp_path: Path) -> None:
    fixture = _fixture(tmp_path, private=True)
    with _client(fixture) as (client, _, _):
        detail_response = client.get(f"{BASE}/{RUN_ID}")
        assert detail_response.status_code == 200
        detail = detail_response.json()
        stages = {stage["stage"]: stage for stage in detail["report"]["stages"]}
        assert set(stages) == {"lint", *PRIVATE_STAGES}
        for name in PRIVATE_STAGES:
            assert set(stages[name]) <= {"stage", "status", "attempt"}
        assert "PRIVATE_FIXTURE" not in detail_response.text
        assert "must-not-leak" not in detail_response.text
        assert detail["report_artifact"] is None
        assert [item["name"] for item in detail["artifacts"]] == ["rtl"]

        report_response = client.get(f"{BASE}/{RUN_ID}/report")
        assert report_response.status_code == 200
        assert "PRIVATE_FIXTURE" not in report_response.text
        assert "must-not-leak" not in report_response.text

        artifacts_response = client.get(f"{BASE}/{RUN_ID}/artifacts")
        assert artifacts_response.status_code == 200
        assert [item["name"] for item in artifacts_response.json()["items"]] == ["rtl"]
        assert client.get(f"{BASE}/{RUN_ID}/artifacts/report?version=1").status_code == 404
        assert client.get(f"{BASE}/{RUN_ID}/artifacts/private-evidence?version=1").status_code == 404
        assert client.get(f"{BASE}/{RUN_ID}/export").status_code == 404


def test_unmapped_run_never_falls_back_to_local_artifact_bytes(tmp_path: Path) -> None:
    fixture = _fixture(tmp_path)
    read = Mock(wraps=fixture.store.read_authoritative_bytes)
    fixture.store.read_authoritative_bytes = read  # type: ignore[method-assign]

    with _client(fixture, mapped=False) as (client, _, archives):
        paths = (
            f"{BASE}/{RUN_ID}",
            f"{BASE}/{RUN_ID}/report",
            f"{BASE}/{RUN_ID}/artifacts",
            f"{BASE}/{RUN_ID}/artifacts/rtl?version=1",
            f"{BASE}/{RUN_ID}/export",
        )
        for path in paths:
            response = client.get(path)
            assert response.status_code == 404, response.text
            assert response.json()["code"] == "RESOURCE_NOT_FOUND"

    read.assert_not_called()
    assert len(archives.calls) == len(paths)
    assert all(scope == SCOPE and run_id == RUN_ID for scope, run_id in archives.calls)


def test_viewer_can_download_public_history_and_downloads_are_audited(tmp_path: Path) -> None:
    fixture = _fixture(tmp_path)
    with _client(
        fixture,
        subject="user:viewer",
        role=Role.VIEWER,
        visibility=WorkspaceVisibility.SHARED,
    ) as (client, directory, _):
        assert client.get(f"{BASE}/{RUN_ID}").status_code == 200
        assert client.get(f"{BASE}/{RUN_ID}/artifacts/rtl?version=1").status_code == 200
        assert client.get(f"{BASE}/{RUN_ID}/export").status_code == 200

    assert any(
        event.action.value == "download_artifact" and event.outcome.value == "allowed"
        for event in directory.events
    )


def test_unbound_or_invisible_subject_cannot_probe_the_mapping(tmp_path: Path) -> None:
    fixture = _fixture(tmp_path)
    with _client(fixture, subject="user:unbound", role=None) as (client, _, archives):
        response = client.get(f"{BASE}/{RUN_ID}")
        assert response.status_code == 403
        assert response.json()["code"] == "ACCESS_DENIED"
    assert archives.calls == []

    with _client(
        fixture,
        subject="user:viewer",
        role=Role.VIEWER,
        visibility=WorkspaceVisibility.PRIVATE,
    ) as (client, _, archives):
        response = client.get(f"{BASE}/{RUN_ID}/artifacts/rtl?version=1")
        assert response.status_code == 404
        assert response.json()["code"] == "RESOURCE_NOT_FOUND"
    assert archives.calls == []

    with _client(fixture) as (client, _, archives):
        response = client.get(
            "/api/v3/workspaces/acme/chip/other/legacy-runs/legacy-run-1"
        )
        assert response.status_code == 404
        assert response.json()["code"] == "RESOURCE_NOT_FOUND"
    assert archives.calls == []


def test_corrupt_report_bytes_fail_closed_without_returning_content(tmp_path: Path) -> None:
    fixture = _fixture(tmp_path)
    fixture.store.path_of(fixture.report_ref).write_bytes(b"tampered")
    with _client(fixture) as (client, _, _):
        response = client.get(f"{BASE}/{RUN_ID}")
        assert response.status_code == 500
        assert response.json()["code"] == "ARTIFACT_INTEGRITY_ERROR"
        assert b"tampered" not in response.content


def test_v3_app_factory_registers_native_history_without_old_runner(
    tmp_path: Path,
) -> None:
    database = MagicMock()
    database.connection.return_value.__enter__.return_value = MagicMock()
    database.fetch_all.return_value = []

    app = create_v3_app(
        settings=EnterpriseSettings(auth_mode=AuthMode.OIDC),
        oidc=cast(Any, Mock()),
        database=cast(Any, database),
        # 装配期会构造统一证据存储，必须给一个支持原子条件创建的后端；
        # 生产对应 CDA_STORAGE_BACKEND=minio+mysql。
        artifacts=ArtifactStore(tmp_path, backend=_ConditionalBucket()),
    )
    prefix = "/api/v3/workspaces/{tenant}/{project}/{workspace}/legacy-runs/{legacy_run_id}"
    expected_routes = {
        prefix,
        f"{prefix}/report",
        f"{prefix}/artifacts",
        f"{prefix}/artifacts/{{name}}",
        f"{prefix}/export",
    }
    registered_routes = {getattr(route, "path", None) for route in app.routes}
    assert expected_routes <= registered_routes

    with TestClient(app) as client:
        health = client.get("/api/v3/health")
        assert health.status_code == 200, health.text
        assert health.json()["auth"] == "oidc"


def test_v3_app_factory_refuses_store_without_conditional_create(tmp_path: Path) -> None:
    """统一证据要求原子条件创建：后端不具备时必须 fail-closed，不得静默降级。"""
    database = MagicMock()
    database.connection.return_value.__enter__.return_value = MagicMock()
    database.fetch_all.return_value = []

    with pytest.raises(ConfigurationError) as excinfo:
        create_v3_app(
            settings=EnterpriseSettings(auth_mode=AuthMode.OIDC),
            oidc=cast(Any, Mock()),
            database=cast(Any, database),
            artifacts=ArtifactStore(tmp_path),
        )

    assert "原子条件创建" in str(excinfo.value)
