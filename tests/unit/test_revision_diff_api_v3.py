"""Revision Diff v3 路由（阶段十三 P1-B）：只比较设计输入。

这里用内存替身验证路由语义与 diff 口径：

* ``snapshot_hash`` 相同 → ``identical`` 且不带任何差异段；
* 文件增删改给出统一 diff，配置/参数/约束分别成段；
* 无 ``declared_ports`` 时结构来源为 ``unknown``，端口列表为空（不猜）；
* 超大文件 diff 截断为文件级摘要，不静默视为相同；
* 跨设计/非法标识/无读权限在进入 diff 之前被拒。

真实字节与 verify-on-read 由 ``tests/integration/test_design_diff_mysql.py`` 覆盖。
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any, cast

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.api.v3.config import EnterpriseSettings
from app.api.v3.deps import (
    EnterpriseContext,
    Identity,
    get_context,
    get_identity,
)
from app.api.v3.diffs import register_diff_routes
from app.design.models import DesignDraftBody, DesignRecord, DesignRevisionRecord
from app.design.service import RevisionSnapshot, build_manifest
from app.errors import ChipDesignError, ResourceNotFoundError
from app.models.artifacts import ArtifactRef
from app.models.design_snapshot import text_digest
from app.models.enums import ArtifactKind
from app.security.authorization import (
    AuditEvent,
    AuthorizationService,
    WorkspaceVisibility,
)
from app.security.identity import Principal, PrincipalKind, RoleBinding
from app.security.scope import ResourceScope, Role

ACTOR = "user:alice"
DESIGN_ID = "a" * 32
OTHER_DESIGN_ID = "b" * 32
NOW = datetime(2026, 1, 1, tzinfo=UTC)
ENTRY = "module fifo(input clk);\nendmodule\n"
UPDATED = "module fifo(input clk, input rst);\nendmodule\n"
CLEAN = "sha256:" + "1" * 64
DIRTY = "sha256:" + "2" * 64


def _ref(run_id: str, index: int, checksum: str = CLEAN) -> ArtifactRef:
    return ArtifactRef(
        run_id=run_id,
        name=f"file-{index}",
        version=1,
        filename="fifo.sv",
        checksum=checksum,
        size_bytes=1,
        media_type="text/x-systemverilog",
        kind=ArtifactKind.RTL,
    )


def _snapshot(
    design_id: str,
    *,
    revision_id: str,
    seq: int,
    files: list[dict[str, str]],
    top_module: str = "fifo",
    entry_file: str = "rtl/fifo.sv",
    ports: list[dict[str, Any]] | None = None,
    parameters: dict[str, int] | None = None,
    constraints: list[dict[str, str]] | None = None,
    formal: dict[str, Any] | None = None,
) -> RevisionSnapshot:
    body = DesignDraftBody.model_validate(
        {
            "schema": 3,
            "design_id": design_id,
            "top_module": top_module,
            "entry_file": entry_file,
            "files": files,
            "include_dirs": ["."],
            "parameters": parameters or {},
            "declared_ports": ports,
            "constraints": constraints or [],
            "design_configuration": {
                "verification_package": "legacy",
                "formal": formal,
            },
        }
    )
    identity = body.to_identity(design_key="fifo")
    manifest = build_manifest(
        identity,
        seq=seq,
        parent_revision_id=None,
        # artifact.checksum 必须等于 identity 里的 file_digest，否则 manifest 自检不过。
        files_by_path={
            item.path: _ref(f"design-{design_id}", index, text_digest(item.text))
            for index, item in enumerate(body.files)
        },
        created_by=ACTOR,
        created_at=NOW,
    )
    record = DesignRevisionRecord(
        design_revision_id=revision_id,
        scope=_workspace(),
        design_id=design_id,
        seq=seq,
        snapshot_hash=identity.snapshot_hash,
        files_digest=identity.files_digest,
        design_config_hash=identity.design_config_hash,
        manifest_ref=_ref(f"design-{design_id}", 99),
        entry_file=body.entry_file,
        top_module=body.top_module,
        verification_package=body.design_configuration.verification_package,
        file_count=len(body.files),
        total_bytes=sum(len(item.text.encode("utf-8")) for item in body.files),
        created_by=ACTOR,
        created_at=NOW,
    )
    return RevisionSnapshot(
        revision=record,
        manifest=manifest,
        body=body,
        texts={item.path: item.text for item in body.files},
    )


class _Store:
    def __init__(self, designs: dict[str, DesignRecord]) -> None:
        self._designs = designs

    def get(self, *, scope: ResourceScope, design_id: str) -> DesignRecord | None:
        record = self._designs.get(design_id)
        return record if record is not None and record.scope.scope_key == scope.scope_key else None


class _Service:
    def __init__(self, snapshots: dict[str, RevisionSnapshot]) -> None:
        self._snapshots = snapshots

    def read_revision(self, *, scope: ResourceScope, revision_id: str) -> RevisionSnapshot:
        snapshot = self._snapshots.get(revision_id)
        if snapshot is None or snapshot.revision.scope.scope_key != scope.scope_key:
            raise ResourceNotFoundError("revision 不存在", revision_id=revision_id)
        return snapshot


class _Bindings:
    def get(self, *, run_id: str, scope: ResourceScope) -> None:
        return None


class _Directory:
    def __init__(self, bindings: dict[str, tuple[RoleBinding, ...]]) -> None:
        self._bindings = bindings
        self.events: list[AuditEvent] = []

    def bindings_for(self, subject: str) -> tuple[RoleBinding, ...]:
        return tuple(self._bindings.get(subject, ()))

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


def _workspace() -> ResourceScope:
    return ResourceScope.workspace_scope("acme", "chip", "main", ACTOR)


def _design(design_id: str = DESIGN_ID) -> DesignRecord:
    return DesignRecord(
        design_id=design_id,
        scope=_workspace(),
        design_key="fifo",
        source="user",
        status="active",
        display_name="fifo",
        top_module="fifo",
        head_revision_id=None,
        head_seq=0,
        draft_version=0,
        draft_checksum=None,
        created_by=ACTOR,
        created_at=NOW,
        updated_at=NOW,
    )


@contextmanager
def _client(
    *, role: Role | None = Role.DEVELOPER
) -> Iterator[tuple[TestClient, dict[str, RevisionSnapshot]]]:
    scope = _workspace()
    snapshots: dict[str, RevisionSnapshot] = {}
    app = FastAPI()
    designs = {DESIGN_ID: _design(), OTHER_DESIGN_ID: _design(OTHER_DESIGN_ID)}
    register_diff_routes(
        app,
        store=cast(Any, _Store(designs)),
        service=cast(Any, _Service(snapshots)),
        bindings=cast(Any, _Bindings()),
    )

    binding = None if role is None else RoleBinding(scope=scope, role=role)
    directory = _Directory({} if binding is None else {ACTOR: (binding,)})
    principal = Principal(
        subject=ACTOR,
        kind=PrincipalKind.USER,
        issuer="https://idp",
        bindings=() if binding is None else (binding,),
    )
    context = EnterpriseContext(
        settings=EnterpriseSettings(),
        database=cast(Any, None),
        directory=cast(Any, directory),
        spaces=cast(Any, _Spaces(scope)),
        sessions=cast(Any, None),
        authz=AuthorizationService(directory),
        tokens=cast(Any, None),
        artifacts=cast(Any, None),
        legacy=cast(Any, None),
        oidc=None,
        local_tokens=cast(Any, None),
    )

    @app.exception_handler(ChipDesignError)
    async def _on_error(_: Any, exc: ChipDesignError) -> JSONResponse:
        return JSONResponse(status_code=exc.http_status, content=exc.public_dict())

    app.dependency_overrides[get_context] = lambda: context
    app.dependency_overrides[get_identity] = lambda: Identity(principal=principal, via="session")
    with TestClient(app) as client:
        yield client, snapshots


BASE = f"/api/v3/workspaces/acme/chip/main/designs/{DESIGN_ID}/revisions"


def _diff(client: TestClient, left: RevisionSnapshot, right: RevisionSnapshot) -> dict[str, Any]:
    response = client.get(
        f"{BASE}/{left.revision.design_revision_id}/diff/{right.revision.design_revision_id}"
    )
    assert response.status_code == 200, response.text
    return response.json()


# --------------------------------------------------------------------------- 输入比较


def test_identical_snapshot_reports_no_differences_and_stable_digest() -> None:
    with _client() as (client, snapshots):
        left = _snapshot(DESIGN_ID, revision_id="1" * 32, seq=1, files=[{"path": "rtl/fifo.sv", "text": ENTRY}])
        right = _snapshot(DESIGN_ID, revision_id="2" * 32, seq=2, files=[{"path": "rtl/fifo.sv", "text": ENTRY}])
        snapshots[left.revision.design_revision_id] = left
        snapshots[right.revision.design_revision_id] = right

        first = _diff(client, left, right)
        assert first["identical"] is True
        assert first["hashes"] == {
            "snapshot_equal": True,
            "files_digest_equal": True,
            "design_config_equal": True,
        }
        assert first["files"] == {"added": [], "removed": [], "modified": [], "truncated": False}
        assert first["constraints"] == {"added": [], "removed": [], "changed": []}
        assert first["design_configuration"]["changed"] == []
        assert first["diff_digest"].startswith("sha256:")
        # 同一对输入两次调用必须一致。
        assert _diff(client, left, right)["diff_digest"] == first["diff_digest"]


def test_file_add_remove_and_modified_hunks() -> None:
    with _client() as (client, snapshots):
        left = _snapshot(
            DESIGN_ID,
            revision_id="1" * 32,
            seq=1,
            files=[
                {"path": "rtl/fifo.sv", "text": ENTRY},
                {"path": "rtl/old.sv", "text": "module old;\nendmodule\n"},
            ],
        )
        right = _snapshot(
            DESIGN_ID,
            revision_id="2" * 32,
            seq=2,
            files=[
                {"path": "rtl/fifo.sv", "text": UPDATED},
                {"path": "rtl/new.sv", "text": "module new;\nendmodule\n"},
            ],
        )
        snapshots[left.revision.design_revision_id] = left
        snapshots[right.revision.design_revision_id] = right

        payload = _diff(client, left, right)
        assert payload["identical"] is False
        assert payload["hashes"]["files_digest_equal"] is False
        assert payload["files"]["added"] == ["rtl/new.sv"]
        assert payload["files"]["removed"] == ["rtl/old.sv"]
        modified = payload["files"]["modified"]
        assert [item["path"] for item in modified] == ["rtl/fifo.sv"]
        assert modified[0]["hunks"] and modified[0]["hunks"][0].startswith("@@")
        assert "-module fifo(input clk);" in modified[0]["hunks"]
        assert "+module fifo(input clk, input rst);" in modified[0]["hunks"]


def test_configuration_only_change_skips_file_diff() -> None:
    with _client() as (client, snapshots):
        base = {"mode": "bmc", "depth": 20, "tasks": []}
        deeper = {"mode": "bmc", "depth": 40, "tasks": []}
        left = _snapshot(
            DESIGN_ID,
            revision_id="1" * 32,
            seq=1,
            files=[{"path": "rtl/fifo.sv", "text": ENTRY}],
            formal=base,
        )
        right = _snapshot(
            DESIGN_ID,
            revision_id="2" * 32,
            seq=2,
            files=[{"path": "rtl/fifo.sv", "text": ENTRY}],
            formal=deeper,
        )
        snapshots[left.revision.design_revision_id] = left
        snapshots[right.revision.design_revision_id] = right

        payload = _diff(client, left, right)
        assert payload["hashes"]["files_digest_equal"] is True
        assert payload["hashes"]["design_config_equal"] is False
        assert payload["files"]["modified"] == []
        changed = {item["key"]: (item["a"], item["b"]) for item in payload["design_configuration"]["changed"]}
        assert changed["formal.depth"] == (20, 40)


def test_parameters_are_reported_under_design_configuration() -> None:
    with _client() as (client, snapshots):
        left = _snapshot(
            DESIGN_ID,
            revision_id="1" * 32,
            seq=1,
            files=[{"path": "rtl/fifo.sv", "text": ENTRY}],
            parameters={"DATA_WIDTH": 8, "DEPTH": 16},
        )
        right = _snapshot(
            DESIGN_ID,
            revision_id="2" * 32,
            seq=2,
            files=[{"path": "rtl/fifo.sv", "text": ENTRY}],
            parameters={"DATA_WIDTH": 16, "DEPTH": 16},
        )
        snapshots[left.revision.design_revision_id] = left
        snapshots[right.revision.design_revision_id] = right

        payload = _diff(client, left, right)
        parameters = payload["design_configuration"]["parameters"]
        assert parameters["added"] == [] and parameters["removed"] == []
        assert parameters["changed"] == [{"name": "DATA_WIDTH", "a": 8, "b": 16}]


def test_declared_ports_missing_is_unknown_without_guessing() -> None:
    with _client() as (client, snapshots):
        ports = [{"name": "clk", "direction": "input", "width": 1}]
        left = _snapshot(
            DESIGN_ID,
            revision_id="1" * 32,
            seq=1,
            files=[{"path": "rtl/fifo.sv", "text": ENTRY}],
            ports=ports,
        )
        right = _snapshot(
            DESIGN_ID,
            revision_id="2" * 32,
            seq=2,
            files=[{"path": "rtl/fifo.sv", "text": UPDATED}],
        )
        snapshots[left.revision.design_revision_id] = left
        snapshots[right.revision.design_revision_id] = right

        structure = _diff(client, left, right)["structure"]
        assert structure["source"] == "unknown"
        assert structure["unverified"] is True
        assert structure["reason"] == "declared_ports_missing:b"
        assert structure["ports"] == {
            "added": [],
            "removed": [],
            "changed": [],
            "reordered": False,
        }
        assert structure["hierarchy"]["unverified"] is True


def test_declared_port_changes_and_reorder_are_reported() -> None:
    with _client() as (client, snapshots):
        old_ports = [
            {"name": "clk", "direction": "input", "width": 1},
            {"name": "din", "direction": "input", "width": 8},
        ]
        new_ports = [
            {"name": "clk", "direction": "input", "width": 2},
            {"name": "dout", "direction": "output", "width": 8},
        ]
        left = _snapshot(
            DESIGN_ID,
            revision_id="1" * 32,
            seq=1,
            files=[{"path": "rtl/fifo.sv", "text": ENTRY}],
            ports=old_ports,
        )
        right = _snapshot(
            DESIGN_ID,
            revision_id="2" * 32,
            seq=2,
            files=[{"path": "rtl/fifo.sv", "text": UPDATED}],
            ports=new_ports,
        )
        snapshots[left.revision.design_revision_id] = left
        snapshots[right.revision.design_revision_id] = right

        structure = _diff(client, left, right)["structure"]
        assert structure["source"] == "declared"
        assert structure["unverified"] is False
        assert [item["name"] for item in structure["ports"]["added"]] == ["dout"]
        assert [item["name"] for item in structure["ports"]["removed"]] == ["din"]
        assert structure["ports"]["changed"] == [
            {
                "module": "fifo",
                "name": "clk",
                "direction_a": "input",
                "direction_b": "input",
                "width_a": 1,
                "width_b": 2,
            }
        ]

        reordered = [old_ports[1], old_ports[0]]
        other = _snapshot(
            DESIGN_ID,
            revision_id="3" * 32,
            seq=3,
            files=[{"path": "rtl/fifo.sv", "text": ENTRY}],
            ports=reordered,
        )
        snapshots[other.revision.design_revision_id] = other
        assert _diff(client, left, other)["structure"]["ports"]["reordered"] is True


def test_constraint_and_module_changes_are_reported() -> None:
    with _client() as (client, snapshots):
        left = _snapshot(
            DESIGN_ID,
            revision_id="1" * 32,
            seq=1,
            files=[{"path": "rtl/fifo.sv", "text": ENTRY}],
            ports=[{"name": "clk", "direction": "input", "width": 1}],
            constraints=[{"name": "fifo_assertions", "kind": "sva", "digest": CLEAN}],
        )
        right = _snapshot(
            DESIGN_ID,
            revision_id="2" * 32,
            seq=2,
            top_module="fifo_v2",
            files=[{"path": "rtl/fifo.sv", "text": UPDATED}],
            ports=[{"name": "clk", "direction": "input", "width": 1}],
            constraints=[{"name": "fifo_assertions", "kind": "sva", "digest": DIRTY}],
        )
        snapshots[left.revision.design_revision_id] = left
        snapshots[right.revision.design_revision_id] = right

        payload = _diff(client, left, right)
        changed = payload["constraints"]["changed"]
        assert changed == [
            {
                "name": "fifo_assertions",
                "kind_a": "sva",
                "kind_b": "sva",
                "digest_a": CLEAN,
                "digest_b": DIRTY,
            }
        ]
        assert payload["structure"]["modules"] == {
            "added": ["fifo_v2"],
            "removed": ["fifo"],
            "renamed": [],
        }


def test_large_file_diff_is_truncated_to_file_level_summary() -> None:
    with _client() as (client, snapshots):
        def text(marker: str) -> str:
            lines = [f"// line {index:04d} {marker}{'x' * 48}" for index in range(2000)]
            return "module fifo;\n" + "\n".join(lines) + "\nendmodule\n"

        left = _snapshot(DESIGN_ID, revision_id="1" * 32, seq=1, files=[{"path": "rtl/fifo.sv", "text": text("a")}])
        right = _snapshot(DESIGN_ID, revision_id="2" * 32, seq=2, files=[{"path": "rtl/fifo.sv", "text": text("b")}])
        snapshots[left.revision.design_revision_id] = left
        snapshots[right.revision.design_revision_id] = right

        payload = _diff(client, left, right)
        assert payload["files"]["truncated"] is True
        entry = payload["files"]["modified"][0]
        assert entry["truncated"] is True and entry["hunks"] == []
        assert entry["size_a"] > 64 * 1024


# --------------------------------------------------------------------------- 拒绝路径


def test_foreign_revision_is_not_found() -> None:
    with _client() as (client, snapshots):
        left = _snapshot(DESIGN_ID, revision_id="1" * 32, seq=1, files=[{"path": "rtl/fifo.sv", "text": ENTRY}])
        foreign = _snapshot(
            OTHER_DESIGN_ID, revision_id="2" * 32, seq=1, files=[{"path": "rtl/fifo.sv", "text": UPDATED}]
        )
        snapshots[left.revision.design_revision_id] = left
        snapshots[foreign.revision.design_revision_id] = foreign

        response = client.get(
            f"{BASE}/{left.revision.design_revision_id}/diff/{foreign.revision.design_revision_id}"
        )
        assert response.status_code == 404
        assert "不属于该设计" in response.json()["message"]


def test_invalid_revision_id_is_rejected_before_service() -> None:
    with _client() as (client, _):
        response = client.get(f"{BASE}/not-a-revision/diff/{'2' * 32}")
        assert response.status_code == 422
        assert "base_revision_id" in response.json()["message"]


def test_reader_without_binding_is_denied() -> None:
    with _client(role=None) as (client, snapshots):
        left = _snapshot(DESIGN_ID, revision_id="1" * 32, seq=1, files=[{"path": "rtl/fifo.sv", "text": ENTRY}])
        snapshots[left.revision.design_revision_id] = left
        response = client.get(
            f"{BASE}/{left.revision.design_revision_id}/diff/{left.revision.design_revision_id}"
        )
        assert response.status_code == 403
        assert response.json()["code"] == "ACCESS_DENIED"
