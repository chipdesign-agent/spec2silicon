"""P0-C：Run ↔ Revision 绑定、L1 物化与 v2 提交三步序（不触库）。"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from app.design.binding import (
    BINDING_SCHEMA_VERSION,
    build_binding,
    config_hash_for,
)
from app.design.intake import LEGACY_ACTOR, RevisionRunIntake
from app.design.models import DRAFT_SCHEMA_VERSION, CommitResult, DesignDraftBody, DesignRecord, DraftState
from app.design.service import DesignService
from app.errors import (
    ArtifactIntegrityError,
    InvalidRequestError,
    ResourceNotFoundError,
)
from app.models.design_snapshot import RunConfigOverrides, text_digest
from app.security.scope import ResourceScope
from app.storage.artifact_store import ArtifactStore

DESIGN_ID = "3f6c9e0b8a1d4a2c9f7e5b3a1c0d2e4f"
NOW = datetime(2026, 11, 25, 10, 12, 33, 412000, tzinfo=UTC)
REPO_ROOT = Path(__file__).resolve().parents[2]
ENTRY_TEXT = "module fifo; endmodule\n"
PKG_TEXT = "package fifo_pkg;\nendpackage\n"
HEADER_TEXT = "`define WIDTH 8\n"
TERMINAL = {"PASSED", "FAILED", "BLOCKED", "INTERRUPTED", "ERROR"}


def scope() -> ResourceScope:
    return ResourceScope.workspace_scope("t1", "p1", "w1", "user:alice")


def design(**changes: object) -> DesignRecord:
    payload: dict[str, object] = {
        "design_id": DESIGN_ID,
        "scope": scope(),
        "design_key": "fifo",
        "source": "user",
        "status": "active",
        "display_name": "FIFO",
        "top_module": "fifo",
        "head_revision_id": None,
        "head_seq": 0,
        "draft_version": 3,
        "draft_checksum": None,
        "created_by": "user:alice",
        "created_at": NOW,
        "updated_at": NOW,
    }
    return DesignRecord(**{**payload, **changes})


def draft(**changes: object) -> DesignDraftBody:
    payload: dict[str, object] = {
        "schema": DRAFT_SCHEMA_VERSION,
        "design_id": DESIGN_ID,
        "top_module": "fifo",
        "entry_file": "rtl/fifo.sv",
        "files": [
            {"path": "rtl/fifo_pkg.sv", "text": PKG_TEXT},
            {"path": "rtl/fifo.sv", "text": ENTRY_TEXT},
            {"path": "rtl/fifo_defs.svh", "role": "header", "text": HEADER_TEXT},
        ],
        "include_dirs": [".", "rtl"],
        "parameters": {"DATA_WIDTH": 8, "DEPTH": 16},
        "declared_ports": [
            {"name": "clk", "direction": "input", "width": 1},
            {"name": "dout", "direction": "output", "width": 8},
        ],
        "design_configuration": {
            "verification_package": "legacy",
            "synthesis": {"target": "generic", "clock_period_ns": 10},
            "formal": {"mode": "prove", "depth": 40, "tasks": []},
        },
    }
    return DesignDraftBody.model_validate({**payload, **changes})


class FakeDesignStore:
    """只实现服务用到的三个方法；MySQL 语义由集成测试覆盖。"""

    def __init__(self, record: DesignRecord) -> None:
        self.record = record
        self.revisions: dict[str, Any] = {}

    def commit_revision(
        self,
        *,
        scope: ResourceScope,
        design_id: str,
        revision: object,
        files: tuple[object, ...],
        expected_draft_version: int,
    ) -> CommitResult:
        assert design_id == self.record.design_id
        assert len(files) == revision.file_count  # type: ignore[attr-defined]
        self.revisions[revision.design_revision_id] = revision  # type: ignore[attr-defined]
        return CommitResult(revision=revision, created=True)  # type: ignore[arg-type]

    def get_revision(self, *, scope: ResourceScope, revision_id: str) -> object | None:
        return self.revisions.get(revision_id)

    def put_draft(
        self, *, scope: ResourceScope, design_id: str, body: DesignDraftBody,
        expected_version: int, actor: str, now: datetime,
    ) -> DraftState:
        return DraftState(body=body, checksum=body.checksum(), version=expected_version + 1,
                          updated_by=actor, updated_at=now)


class Committed:
    def __init__(self, tmp_path: Path, *, body: DesignDraftBody | None = None) -> None:
        self.artifacts = ArtifactStore(tmp_path / "artifacts")
        self.store = FakeDesignStore(design())
        self.service = DesignService(self.store, self.artifacts)  # type: ignore[arg-type]
        self.scope = scope()
        self.revision = self.service.commit(
            scope=self.scope, design=design(), body=body or draft(), expected_draft_version=3,
            actor="user:alice", now=NOW, message="init",
        ).revision
        self.snapshot = self.service.read_revision(
            scope=self.scope, revision_id=self.revision.design_revision_id
        )

    def binding(self, run_id: str = "run-a", **kwargs: Any):
        payload: dict[str, Any] = {
            "run_id": run_id, "snapshot": self.snapshot, "overrides": None,
            "created_by": LEGACY_ACTOR, "created_at": NOW,
        }
        return build_binding(**{**payload, **kwargs})

    def intake(self) -> RevisionRunIntake:
        return RevisionRunIntake(designs=self.service, scope=self.scope)


# --------------------------------------------------------------------------- 绑定


def test_binding_checksum_is_stable_and_audit_fields_stay_out(tmp_path: Path) -> None:
    committed = Committed(tmp_path)
    first = committed.binding()
    assert first.recompute_checksum() == first.binding_checksum
    assert first.payload()["schema_version"] == BINDING_SCHEMA_VERSION
    assert "created_at" not in first.payload() and "created_by" not in first.payload()

    # 审计字段改动不改变"输入是否一致"的判定。
    audited = committed.binding(created_by="someone:else", created_at=NOW.replace(hour=11))
    assert audited.binding_checksum == first.binding_checksum
    # run_id 进 checksum：同内容换一个 run 就是另一份承诺。
    assert committed.binding(run_id="run-b").binding_checksum != first.binding_checksum

    assert first.config_hash == config_hash_for(
        committed.revision.design_config_hash, RunConfigOverrides()
    )
    # 换跑法只改 run 级哈希，设计身份不动。
    noisy = committed.binding(run_id="run-c", overrides=RunConfigOverrides(
        simulation=RunConfigOverrides().simulation.model_copy(update={"seed": 7})
    ))
    assert noisy.config_hash != first.config_hash
    assert noisy.snapshot_hash == first.snapshot_hash


def test_artifact_created_at_is_projected_out_of_checksum(tmp_path: Path) -> None:
    binding = Committed(tmp_path).binding()
    bumped = tuple(
        replace(item, artifact=item.artifact.model_copy(
            update={"created_at": datetime(2031, 1, 1, tzinfo=UTC)}
        ))
        for item in binding.inputs
    )
    assert replace(binding, inputs=bumped).recompute_checksum() == binding.binding_checksum
    assert bumped[0].payload()["artifact"] == binding.inputs[0].payload()["artifact"]


def test_tampering_any_bound_field_changes_checksum(tmp_path: Path) -> None:
    binding = Committed(tmp_path).binding()
    poisoned = replace(
        binding,
        inputs=(replace(binding.inputs[0], file_digest=text_digest("module evil; endmodule\n")),
                *binding.inputs[1:]),
    )
    assert poisoned.recompute_checksum() != binding.binding_checksum
    assert replace(binding, top_module="uart").recompute_checksum() != binding.binding_checksum


def test_same_revision_two_runs_share_inputs(tmp_path: Path) -> None:
    committed = Committed(tmp_path)
    first, second = committed.binding("run-a"), committed.binding("run-b")
    assert [item.payload() for item in first.inputs] == [item.payload() for item in second.inputs]
    assert first.snapshot_hash == second.snapshot_hash
    assert first.binding_checksum != second.binding_checksum


def test_binding_rejects_artifact_outside_design_namespace(tmp_path: Path) -> None:
    committed = Committed(tmp_path)
    manifest = json.loads(json.dumps(committed.snapshot.manifest))
    manifest["files"][0]["artifact"]["run_id"] = "design-" + "a" * 32
    broken = replace(committed.snapshot, manifest=manifest)
    with pytest.raises(ArtifactIntegrityError, match="命名空间"):
        build_binding(run_id="run-a", snapshot=broken, overrides=None,
                      created_by=LEGACY_ACTOR, created_at=NOW)


def test_binding_rejects_manifest_digest_mismatch(tmp_path: Path) -> None:
    committed = Committed(tmp_path)
    manifest = json.loads(json.dumps(committed.snapshot.manifest))
    manifest["files"][0]["file_digest"] = text_digest("other\n")
    with pytest.raises(ArtifactIntegrityError, match="file_digest"):
        build_binding(run_id="run-a", snapshot=replace(committed.snapshot, manifest=manifest),
                      overrides=None, created_by=LEGACY_ACTOR, created_at=NOW)


# --------------------------------------------------------------------------- L1 入口


def test_intake_materializes_revision_bytes_in_compile_order(tmp_path: Path) -> None:
    committed = Committed(tmp_path)
    prepared = committed.intake().prepare(
        run_id="run-a", design="fifo", verification_package="legacy", parameters=None,
        design_revision_id=committed.revision.design_revision_id, overrides=None, now=NOW,
    )
    assert prepared.binding.created_by == LEGACY_ACTOR
    assert prepared.binding.scope.scope_key == committed.scope.scope_key
    assert prepared.binding.design_revision_id == committed.revision.design_revision_id
    # 顺序 = 草稿提交顺序（编译顺序是语义），文本来自 revision 字节。
    assert [item.path for item in prepared.rtl.files] == [
        "rtl/fifo_pkg.sv", "rtl/fifo.sv", "rtl/fifo_defs.svh",
    ]
    assert {item.path: item.text for item in prepared.rtl.files} == {
        "rtl/fifo_pkg.sv": PKG_TEXT, "rtl/fifo.sv": ENTRY_TEXT, "rtl/fifo_defs.svh": HEADER_TEXT,
    }
    assert prepared.rtl.top == "fifo" and prepared.rtl.entry_file == "rtl/fifo.sv"
    assert prepared.rtl.parameters == {"DATA_WIDTH": 8, "DEPTH": 16}
    assert prepared.rtl.include_dirs == (".", "rtl")


def test_intake_rejects_revision_from_another_top(tmp_path: Path) -> None:
    committed = Committed(tmp_path)
    with pytest.raises(InvalidRequestError, match="顶层模块"):
        committed.intake().prepare(
            run_id="run-a", design="uart", verification_package="legacy", parameters=None,
            design_revision_id=committed.revision.design_revision_id, overrides=None, now=NOW,
        )


def test_intake_rejects_package_switch_without_new_revision(tmp_path: Path) -> None:
    committed = Committed(tmp_path)
    with pytest.raises(InvalidRequestError, match="验证包"):
        committed.intake().prepare(
            run_id="run-a", design="fifo", verification_package="enhanced-v1", parameters=None,
            design_revision_id=committed.revision.design_revision_id, overrides=None, now=NOW,
        )


def test_intake_rejects_parameters_that_differ_from_revision(tmp_path: Path) -> None:
    committed = Committed(tmp_path, body=draft(parameters={"DATA_WIDTH": 8, "DEPTH": 32}))
    with pytest.raises(InvalidRequestError, match="运行参数"):
        committed.intake().prepare(
            run_id="run-a", design="fifo", verification_package="legacy", parameters=None,
            design_revision_id=committed.revision.design_revision_id, overrides=None, now=NOW,
        )


def test_intake_rejects_unknown_or_malformed_revision(tmp_path: Path) -> None:
    committed = Committed(tmp_path)
    intake = committed.intake()
    with pytest.raises(InvalidRequestError):
        intake.prepare(run_id="run-a", design="fifo", verification_package="legacy",
                       parameters=None, design_revision_id="XYZ", overrides=None, now=NOW)
    with pytest.raises(ResourceNotFoundError):
        intake.prepare(run_id="run-a", design="fifo", verification_package="legacy",
                       parameters=None, design_revision_id="f" * 32, overrides=None, now=NOW)
