"""P0-B：设计草稿 → revision → 读取/恢复（不触库）。"""

from __future__ import annotations

import ast
import inspect
import json
import re
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.design import models as design_models
from app.design import store as design_store
from app.design.models import (
    DRAFT_SCHEMA_VERSION,
    CommitResult,
    DesignDraftBody,
    DesignRecord,
    DraftState,
)
from app.design.service import (
    DesignService,
    build_manifest,
    design_namespace,
)
from app.errors import ArtifactIntegrityError, InvalidRequestError
from app.models.artifacts import ArtifactRef
from app.models.design_snapshot import text_digest
from app.models.enums import ArtifactKind
from app.security.scope import ResourceScope
from app.storage.artifact_store import ArtifactStore

DESIGN_ID = "3f6c9e0b8a1d4a2c9f7e5b3a1c0d2e4f"
NOW = datetime(2026, 11, 25, 10, 12, 33, 412000, tzinfo=UTC)
ENTRY_TEXT = "module fifo; endmodule\n"
PKG_TEXT = "package fifo_pkg;\nendpackage\n"
HEADER_TEXT = "`define WIDTH 8\n"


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
        "constraints": [{"name": "fifo_assertions", "kind": "sva", "digest": text_digest("assert (1);")}],
        "design_configuration": {
            "verification_package": "legacy",
            "synthesis": {"target": "generic", "clock_period_ns": 10},
            "formal": {"mode": "prove", "depth": 40, "tasks": ["fifo_assertions"]},
        },
    }
    return DesignDraftBody.model_validate({**payload, **changes})


class FakeStore:
    """只实现服务用到的四个方法；DB 语义由集成测试覆盖。"""

    def __init__(self, record: DesignRecord) -> None:
        self.record = record
        self.commits: list[tuple[object, int]] = []
        self.drafts: list[tuple[DesignDraftBody, int]] = []
        self.revisions: dict[str, object] = {}

    def commit_revision(
        self,
        *,
        scope: ResourceScope,
        design_id: str,
        revision: object,
        files: tuple[object, ...],
        expected_draft_version: int,
    ) -> CommitResult:
        assert scope.scope_key == self.record.scope.scope_key and design_id == self.record.design_id
        # 索引行必须与 revision 同事务交给存储层（P2-A 契约）。
        assert len(files) == revision.file_count  # type: ignore[attr-defined]
        self.commits.append((revision, expected_draft_version))
        self.revisions[revision.design_revision_id] = revision  # type: ignore[attr-defined]
        return CommitResult(revision=revision, created=True)  # type: ignore[arg-type]

    def get_revision(self, *, scope: ResourceScope, revision_id: str) -> object | None:
        return self.revisions.get(revision_id)

    def put_draft(
        self,
        *,
        scope: ResourceScope,
        design_id: str,
        body: DesignDraftBody,
        expected_version: int,
        actor: str,
        now: datetime,
    ) -> DraftState:
        self.drafts.append((body, expected_version))
        return DraftState(body=body, checksum=body.checksum(), version=expected_version + 1,
                          updated_by=actor, updated_at=now)


def test_schema_alias_and_compile_order_preserve_submission_order() -> None:
    body = draft()
    assert body.schema_version == DRAFT_SCHEMA_VERSION == 3
    assert body.compile_order == ("rtl/fifo_pkg.sv", "rtl/fifo.sv")
    assert body.payload()["schema"] == 3


def test_draft_only_edit_state_does_not_change_identity() -> None:
    noisy = draft(
        diagram={"nodes": [{"id": "u1"}]},
        toolchain={"execution_target": "default@verilator"},
        base_revision_id="f" * 32,
    )
    # diagram/toolchain/base_revision_id 只属编辑态，绝不进 snapshot_hash。
    assert noisy.to_identity(design_key="fifo").snapshot_hash == draft().to_identity(design_key="fifo").snapshot_hash
    # draft_checksum 覆盖整个草稿（含 diagram/toolchain），用来发现两端分叉。
    assert noisy.checksum() != draft().checksum()


def test_design_level_fields_change_snapshot_hash() -> None:
    baseline = draft().to_identity(design_key="fifo")
    assert draft(parameters={"DATA_WIDTH": 16, "DEPTH": 16}).to_identity(
        design_key="fifo"
    ).snapshot_hash != baseline.snapshot_hash
    assert draft(
        design_configuration={"verification_package": "enhanced-v1"}
    ).to_identity(design_key="fifo").design_config_hash != baseline.design_config_hash


def test_draft_checksum_is_order_insensitive_but_content_sensitive() -> None:
    reordered = draft(parameters={"DEPTH": 16, "DATA_WIDTH": 8})
    assert reordered.checksum() == draft().checksum()
    assert draft(files=[
        {"path": "rtl/fifo_pkg.sv", "text": PKG_TEXT},
        {"path": "rtl/fifo.sv", "text": ENTRY_TEXT + "\n"},
        {"path": "rtl/fifo_defs.svh", "role": "header", "text": HEADER_TEXT},
    ]).checksum() != draft().checksum()


@pytest.mark.parametrize(
    "changes",
    [
        {"entry_file": "rtl/missing.sv"},
        {"entry_file": "rtl/fifo_defs.svh"},
        {"files": [{"path": "rtl/a.sv", "text": ENTRY_TEXT}, {"path": "rtl/A.sv", "text": ENTRY_TEXT}],
         "entry_file": "rtl/a.sv"},
        {"declared_ports": []},
        {"declared_ports": [{"name": "clk", "direction": "input"}, {"name": "clk", "direction": "output"}]},
        {"parameters": {"DEPTH": 2**31}},
        {"design_configuration": {"verification_package": "legacy",
                                  "formal": {"mode": "prove", "tasks": ["missing"]}}},
        {"files": [{"path": "/abs/fifo.sv", "text": ENTRY_TEXT}], "entry_file": "/abs/fifo.sv"},
    ],
)
def test_invalid_drafts_are_rejected(changes: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        draft(**changes)


def test_build_manifest_and_from_manifest_round_trip(tmp_path: Path) -> None:
    store = ArtifactStore(tmp_path / "artifacts")
    body = draft()
    identity = body.to_identity(design_key="fifo")
    refs = {
        item.path: store.put_bytes(
            run_id=design_namespace(DESIGN_ID),
            name=f"file_{text_digest(item.text).split(':', 1)[1][:24]}",
            data=item.text.encode("utf-8"),
            kind=ArtifactKind.RTL,
            filename=Path(item.path).name,
        )
        for item in body.files
    }
    manifest = build_manifest(
        identity,
        seq=1,
        parent_revision_id=None,
        files_by_path=refs,
        created_by="user:alice",
        created_at=NOW,
        message="init",
    )
    assert [entry["path"] for entry in manifest["files"]] == ["rtl/fifo.sv", "rtl/fifo_defs.svh", "rtl/fifo_pkg.sv"]
    assert manifest["compile_order"] == ["rtl/fifo_pkg.sv", "rtl/fifo.sv"]
    restored = DesignDraftBody.from_manifest(
        manifest, {item.path: item.text for item in body.files}, base_revision_id="b" * 32
    )
    # compile_order 必须按清单复原，而不是按 manifest files[] 的排序。
    assert restored.compile_order == body.compile_order
    assert restored.to_identity(design_key="fifo").snapshot_hash == identity.snapshot_hash
    assert restored.to_identity(design_key="fifo").files_digest == identity.files_digest


def test_build_manifest_rejects_missing_or_mismatched_artifact() -> None:
    identity = draft().to_identity(design_key="fifo")
    with pytest.raises(InvalidRequestError):
        build_manifest(identity, seq=1, parent_revision_id=None, files_by_path={},
                       created_by="user:alice", created_at=NOW)
    wrong = ArtifactRef(
        run_id=design_namespace(DESIGN_ID), name="file_x", version=1, filename="fifo.sv",
        checksum=text_digest("other"), size_bytes=1, media_type="text/x-systemverilog",
        kind=ArtifactKind.RTL,
    )
    with pytest.raises(ArtifactIntegrityError):
        build_manifest(identity, seq=1, parent_revision_id=None,
                       files_by_path={entry.path: wrong for entry in identity.files},
                       created_by="user:alice", created_at=NOW)


def test_design_namespace_requires_hex_id() -> None:
    assert design_namespace(DESIGN_ID) == f"design-{DESIGN_ID}"
    for bad in ("", "ABC", DESIGN_ID.upper(), DESIGN_ID + "0"):
        with pytest.raises(InvalidRequestError):
            design_namespace(bad)


def test_commit_then_read_and_tamper_detection(tmp_path: Path) -> None:
    artifacts = ArtifactStore(tmp_path / "artifacts")
    fake = FakeStore(design())
    service = DesignService(fake, artifacts)  # type: ignore[arg-type]
    result = service.commit(
        scope=scope(), design=design(), body=draft(), expected_draft_version=3,
        actor="user:alice", now=NOW, message="init",
    )
    assert result.created is True
    revision = result.revision
    assert revision.seq == 1 and revision.parent_revision_id is None
    assert revision.verification_package == "legacy"
    assert revision.file_count == 3
    assert revision.total_bytes == sum(len(text.encode()) for text in (PKG_TEXT, ENTRY_TEXT, HEADER_TEXT))

    snapshot = service.read_revision(scope=scope(), revision_id=revision.design_revision_id)
    assert snapshot.body.compile_order == draft().compile_order
    assert snapshot.manifest["snapshot_hash"] == revision.snapshot_hash

    # 本地副本被改：读取必须抛完整性错误，不返回"看起来能用"的数据。
    entry_ref = ArtifactRef.model_validate(snapshot.manifest["files"][0]["artifact"])
    artifacts.path_of(entry_ref).write_text("module evil; endmodule\n", encoding="utf-8")
    with pytest.raises(ArtifactIntegrityError):
        service.read_revision(scope=scope(), revision_id=revision.design_revision_id)


def test_manifest_with_valid_checksum_but_wrong_hash_is_rejected(tmp_path: Path) -> None:
    artifacts = ArtifactStore(tmp_path / "artifacts")
    fake = FakeStore(design())
    service = DesignService(fake, artifacts)  # type: ignore[arg-type]
    revision = service.commit(scope=scope(), design=design(), body=draft(), expected_draft_version=3,
                              actor="user:alice", now=NOW).revision
    snapshot = service.read_revision(scope=scope(), revision_id=revision.design_revision_id)

    tampered = json.loads(json.dumps(snapshot.manifest))
    tampered["parameters"]["DATA_WIDTH"] = 16
    ref = artifacts.put_json(run_id=design_namespace(DESIGN_ID), name="snapshot_tampered",
                             payload=tampered, kind=ArtifactKind.REPORT)
    fake.revisions[revision.design_revision_id] = replace(revision, manifest_ref=ref)
    with pytest.raises(ArtifactIntegrityError, match="重算哈希|manifest"):
        service.read_revision(scope=scope(), revision_id=revision.design_revision_id)


def test_restore_writes_draft_with_cas_and_current_head(tmp_path: Path) -> None:
    artifacts = ArtifactStore(tmp_path / "artifacts")
    fake = FakeStore(design())
    service = DesignService(fake, artifacts)  # type: ignore[arg-type]
    revision = service.commit(scope=scope(), design=design(), body=draft(), expected_draft_version=3,
                              actor="user:alice", now=NOW).revision
    head = design(head_revision_id=revision.design_revision_id, head_seq=revision.seq)
    state = service.restore(scope=scope(), design=head, revision_id=revision.design_revision_id,
                            expected_version=4, actor="user:alice", now=NOW)
    body, expected_version = fake.drafts[-1]
    assert expected_version == 4 and state.version == 5
    assert body.base_revision_id == revision.design_revision_id
    assert body.to_identity(design_key="fifo").snapshot_hash == revision.snapshot_hash


def test_store_source_has_no_revision_update_statement() -> None:
    """不变量 3：revision 只 INSERT，靠"没有写入路径"保证不可变。"""

    source = inspect.getsource(design_store)
    tree = ast.parse(source)
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            first = node.body[0] if node.body else None
            if (
                isinstance(first, ast.Expr)
                and isinstance(first.value, ast.Constant)
                and isinstance(first.value.value, str)
            ):
                docstrings.add(id(first.value))
    statements = " ".join(
        node.value for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings
    )
    assert re.search(r"\bUPDATE\s+platform_designs\b", statements)
    assert "platform_design_revisions" in statements
    assert not re.search(r"\b(UPDATE|DELETE)\s+platform_design_revisions\b", statements)


def test_models_module_has_no_placeholder_patches() -> None:
    source = inspect.getsource(design_models)
    assert "_unused" not in source and "_silence_unused_imports" not in source
    assert not re.search(r"^\s*pass\s*$", source, re.MULTILINE)
