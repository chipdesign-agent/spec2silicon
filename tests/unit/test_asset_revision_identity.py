"""identity2 固定图、源码、生成器与验证附件，identity1 fixture 独立保持。"""

import json
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest
from pydantic import ValidationError

from app.design.asset_revision_service import AssetRevisionService
from app.design.draft_assets import DraftArtifacts
from app.design.revision_assets import AssetCommitRequest, execution_snapshot, revision_identity
from app.design.service import DesignService
from app.design.source_draft import SourceDraft
from app.design.store import DesignStore
from app.design.structure import StructureDocument
from app.errors import ArtifactIntegrityError, ConflictError, InvalidRequestError
from app.models.enums import ArtifactKind
from app.models.rtl_bundle import text_bundle_digest
from app.persistence.ide_operations import IdeOperation, IdeOperationStore
from app.storage.artifact_store import ArtifactStore
from tests.unit.test_design_draft import DESIGN_ID, draft, scope
from tests.unit.test_draft_assets import canvas


def documents(tmp_path: Path):
    objects = DraftArtifacts(ArtifactStore(tmp_path))
    source, graph = objects.convert_legacy(draft(diagram=canvas()))
    ref = objects.artifacts.put_text(run_id=f"design-{DESIGN_ID}", name="assertions", text="assert (1);",
                                     kind=ArtifactKind.REPORT)
    payload = source.payload()
    payload["assets"] = [{"path": "checks/fifo.sva", "role": "constraint", "constraint_name": "fifo_assertions",
                          "checksum": ref.checksum, "size_bytes": ref.size_bytes,
                          "artifact": ref.model_dump(mode="json")}]
    return objects, SourceDraft.model_validate(payload), graph


def test_identity2_covers_document_not_only_source_and_preserves_identity1(tmp_path: Path) -> None:
    _, source, graph = documents(tmp_path)
    before = revision_identity(source, graph, "fifo")
    old = draft(diagram=canvas()).to_identity(design_key="fifo")
    assert source.source_identity(design_key="fifo").snapshot_hash == old.snapshot_hash
    assert before.schema_version == 2 and before.snapshot_hash != old.snapshot_hash
    assert before.files_digest == old.files_digest and before.design_config_hash == old.design_config_hash
    changed = graph.payload()
    changed["blocks"]["b1"]["x"] += 1
    after = revision_identity(source, StructureDocument.model_validate(changed), "fifo")
    assert after.snapshot_hash != before.snapshot_hash
    assert after.structure.semantic_checksum == before.structure.semantic_checksum
    moved_source = source.payload()
    moved_source["files"].reverse()
    reordered = revision_identity(SourceDraft.model_validate(moved_source), graph, "fifo")
    assert reordered.snapshot_hash == before.snapshot_hash
    moved_source["compile_order"].reverse()
    reordered_compile = revision_identity(SourceDraft.model_validate(moved_source), graph, "fifo")
    assert reordered_compile.snapshot_hash != before.snapshot_hash


def test_execution_projection_preserves_compile_order_headers_and_identity(tmp_path: Path) -> None:
    objects, source, graph = documents(tmp_path)
    payload = source.payload()
    payload["files"].reverse()
    source = SourceDraft.model_validate(payload)
    identity = revision_identity(source, graph, "fifo")
    revision = SimpleNamespace(snapshot_hash=identity.snapshot_hash, files_digest=identity.files_digest,
                               design_config_hash=identity.design_config_hash)
    manifest = {"schema_version": 2, "snapshot_hash": identity.snapshot_hash}
    projected = execution_snapshot(objects, SimpleNamespace(source=source, revision=revision, manifest=manifest))
    assert projected.body.compile_order == source.compile_order == ("rtl/fifo_pkg.sv", "rtl/fifo.sv")
    assert {file.path: file.role for file in projected.body.files} == {
        file.path: file.role for file in source.files}
    assert projected.texts == {file.path: objects.read_ref(file.artifact).decode("utf-8") for file in source.files}
    assert projected.manifest is manifest and projected.revision is revision
    assert projected.body.to_identity(design_key="fifo").snapshot_hash != identity.snapshot_hash


def test_missing_constraint_bytes_cannot_be_committed_as_identity2(tmp_path: Path) -> None:
    source, graph = DraftArtifacts(ArtifactStore(tmp_path)).convert_legacy(draft())
    with pytest.raises(ValidationError, match="全部约束正文"):
        revision_identity(source, graph, "fifo")


def test_generation_and_verification_assets_are_part_of_identity(tmp_path: Path) -> None:
    objects, source, graph = documents(tmp_path)
    mapping = objects.artifacts.put_json(run_id=f"design-{DESIGN_ID}", name="mapping", payload={"regions": []})
    payload = source.payload()
    payload["generation"] = [{"path": source.files[0].path, "source_checksum": source.files[0].file_digest,
                              "structure_semantic_checksum": graph.semantic_checksum, "generator_version": "gen@1",
                              "mapping": mapping.model_dump(mode="json")}]
    generated = revision_identity(SourceDraft.model_validate(payload), graph, "fifo")
    assert generated.snapshot_hash != revision_identity(source, graph, "fifo").snapshot_hash
    payload["generation"][0]["generator_version"] = "gen@2"
    regenerated = revision_identity(SourceDraft.model_validate(payload), graph, "fifo")
    assert regenerated.snapshot_hash != generated.snapshot_hash
    ref = objects.artifacts.put_text(run_id=f"design-{DESIGN_ID}", name="testbench", text="test content",
                                     kind=ArtifactKind.REPORT)
    original = source.payload()
    original["assets"].append({"path": "tests/test_fifo.py", "role": "testbench", "checksum": ref.checksum,
                               "size_bytes": ref.size_bytes, "artifact": ref.model_dump(mode="json")})
    assert revision_identity(SourceDraft.model_validate(original), graph, "fifo").snapshot_hash != (
        revision_identity(source, graph, "fifo").snapshot_hash
    )
    original["assets"][-1]["path"] = source.files[0].path.upper()
    with pytest.raises(ValidationError, match="路径冲突"):
        SourceDraft.model_validate(original)


def test_upload_metadata_and_base_revision_do_not_change_content_identity(tmp_path: Path) -> None:
    _, source, graph = documents(tmp_path)
    payload = source.payload()
    payload["base_revision_id"] = "a" * 32
    for row, file in zip(payload["files"], source.files, strict=True):
        row["artifact"]["created_at"] = (file.artifact.created_at + timedelta(days=1)).isoformat()
        row["artifact"]["version"] += 1
    after = revision_identity(SourceDraft.model_validate(payload), graph, "fifo")
    assert after.snapshot_hash == revision_identity(source, graph, "fifo").snapshot_hash


def test_external_source_must_match_frozen_file(tmp_path: Path) -> None:
    _, source, graph = documents(tmp_path)
    payload = graph.payload()
    payload["blocks"]["b2"].update(kind="external", external_source={
        "path": source.files[0].path, "checksum": "sha256:" + "0" * 64, "module": "fifo",
    })
    with pytest.raises(ValueError, match="External Block"):
        revision_identity(source, StructureDocument.model_validate(payload), "fifo")


def test_commit_operation_identity_binds_actor_and_request(tmp_path: Path) -> None:
    _, source, graph = documents(tmp_path)
    request = AssetCommitRequest(source_version=0, source_checksum=source.checksum,
                                 structure_version=0, structure_checksum=graph.document_checksum)
    a = AssetRevisionService._operation(scope(), DESIGN_ID, "user:a", "key", request)
    b = AssetRevisionService._operation(scope(), DESIGN_ID, "user:b", "key", request)
    changed = AssetRevisionService._operation(scope(), DESIGN_ID, "user:a", "key",
                                              request.model_copy(update={"message": "different"}))
    assert a.key != b.key and a.checksum != b.checksum
    assert a.key == changed.key and a.checksum != changed.checksum


@pytest.mark.parametrize("field,value", [("scope_key", "another-scope"), ("actor", "user:other"),
                                         ("operation", "import_files"), ("resource", "b" * 32), ("key", "another")])
def test_persistent_operation_is_context_bound(field, value):
    context = dict(scope_key=scope().scope_key, actor="user:a", operation="restore_drafts",
                   resource=DESIGN_ID, key="restore", request={"revision_id": "c" * 32})
    operation = IdeOperation.bind(**context)
    assert operation.key_digest != IdeOperation.bind(**{**context, field: value}).key_digest
    changed = IdeOperation.bind(**{**context, "request": {"revision_id": "d" * 32}})
    assert changed.key_digest == operation.key_digest and changed.request_checksum != operation.request_checksum


@pytest.mark.parametrize("key", ["", "has space", "a" * 129, "slash/key"])
def test_persistent_operation_rejects_bad_keys(key):
    with pytest.raises(InvalidRequestError):
        IdeOperation.bind(scope_key=scope().scope_key, actor="user:a", operation="restore_drafts",
                          resource=DESIGN_ID, key=key, request={})


def test_operation_receipt_rejects_conflict_oversize_and_bad_checksum():
    operation = IdeOperation.bind(scope_key=scope().scope_key, actor="user:a", operation="restore_drafts",
                                  resource=DESIGN_ID, key="restore", request={})
    result = {"source_version": 1, "structure_version": 1}
    row = {"request_checksum": operation.request_checksum, "result_json": json.dumps(result),
           "result_checksum": text_bundle_digest(result)}
    store = IdeOperationStore(SimpleNamespace(fetch_one=lambda *args: row))
    assert store.lookup(None, operation) == result
    row["request_checksum"] = "sha256:" + "0" * 64
    with pytest.raises(ConflictError):
        store.lookup(None, operation)
    row["request_checksum"] = operation.request_checksum
    row["result_json"] = json.dumps({**result, "structure_version": 2})
    with pytest.raises(ArtifactIntegrityError):
        store.lookup(None, operation)
    row["result_json"] = " " * (16 * 1024 + 1)
    with pytest.raises(ArtifactIntegrityError):
        store.lookup(None, operation)


_REV = "e" * 32


def test_legacy_verify_explicitly_rejects_identity2_and_unknown_schema():
    """legacy 链读 identity2/未知 schema 必须指认正确入口，不能落到模糊的哈希重算失败。"""

    manifest = {
        "schema_version": 2, "design_revision_id": _REV, "restored_from": None,
        "snapshot_hash": "sha256:" + "1" * 64, "files_digest": "sha256:" + "2" * 64,
        "design_config_hash": "sha256:" + "3" * 64, "design_id": DESIGN_ID, "seq": 1,
        "parent_revision_id": None, "entry_file": "rtl/fifo.sv", "top_module": "fifo",
    }
    revision = SimpleNamespace(
        design_revision_id=_REV, manifest_ref=None, manifest_identity_required=True, restored_from=None,
        snapshot_hash=manifest["snapshot_hash"], files_digest=manifest["files_digest"],
        design_config_hash=manifest["design_config_hash"], design_id=DESIGN_ID, seq=1,
        parent_revision_id=None, entry_file=manifest["entry_file"], top_module="fifo",
    )
    artifacts = SimpleNamespace(read_text=lambda ref: json.dumps(manifest))
    service = DesignService(cast(DesignStore, SimpleNamespace()), cast(ArtifactStore, artifacts))
    with pytest.raises(ArtifactIntegrityError, match="identity2 Revision"):
        service.verify_revision_record(revision)
    del manifest["schema_version"]
    with pytest.raises(ArtifactIntegrityError, match="未知 Revision identity schema"):
        service.verify_revision_record(revision)
    # identity1 不被分派误伤：落到后续文件校验，而不是身份拒绝。
    manifest["schema_version"] = 1
    with pytest.raises(ArtifactIntegrityError, match="manifest 缺少 files"):
        service.verify_revision_record(revision)
