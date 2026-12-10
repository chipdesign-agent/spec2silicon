"""双草稿模型、字节与摘要；不把模型校验当成任何 EDA 结果。"""

from copy import deepcopy
from dataclasses import replace
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.design.asset_diff import field_deltas, structure_delta, text_hunks
from app.design.asset_files import edited_source
from app.design.draft_assets import DraftArtifacts
from app.design.source_draft import SourceDraft, SourceFile
from app.design.structure import StructureDocument
from app.errors import ArtifactIntegrityError, ArtifactNotFoundError, InvalidRequestError, ResourceNotFoundError
from app.models.enums import ArtifactKind
from app.storage.artifact_store import ArtifactStore
from tests.unit.test_design_draft import DESIGN_ID, draft


def canvas() -> dict:
    return {
        "schema": 2, "design": "fifo", "blocks": {
            "b1": {"id": "b1", "parent_id": None, "name": "input_data", "kind": "io", "width": 8,
                   "x": 40, "y": 60, "io_direction": "input", "collapsed": False,
                   "ports": [{"id": "p1", "name": "q", "direction": "output", "width": 8}]},
            "b2": {"id": "b2", "parent_id": None, "name": "register_data", "kind": "register", "width": 8,
                   "x": 140, "y": 60, "collapsed": False,
                   "ports": [{"id": "p2", "name": "d", "direction": "input", "width": 8}]},
        }, "nets": {"n1": {"id": "n1", "scope_id": None,
                            "from": {"block": "b1", "port": "p1"}, "to": {"block": "b2", "port": "p2"}}},
        "block_order": ["b1", "b2"], "net_order": ["n1"], "cursor": {"block": 3, "net": 2},
    }


def test_legacy_conversion_preserves_bytes_order_and_configuration(tmp_path: Path) -> None:
    objects = DraftArtifacts(ArtifactStore(tmp_path))
    body = draft(diagram=canvas(), toolchain={"execution_target": "default@verilator"})
    source, structure = objects.convert_legacy(body)
    assert source.schema_version == 4 and source.compile_order == body.compile_order
    assert source.legacy_toolchain == body.toolchain
    assert source.source_identity(design_key="fifo").snapshot_hash == body.to_identity(design_key="fifo").snapshot_hash
    assert "diagram" not in source.payload()
    assert all("text" not in file for file in source.payload()["files"])
    for file, old in zip(source.files, body.files, strict=True):
        assert objects.artifacts.read_bytes(file.artifact) == old.text.encode("utf-8")
    for document in (source, structure):
        prepared = objects.prepare(document)
        assert objects.load(prepared) == document
        with pytest.raises(ArtifactIntegrityError):
            objects.load(replace(prepared, checksum="sha256:" + "0" * 64))
        with pytest.raises(ArtifactIntegrityError):
            objects.load(replace(prepared, design_id="a" * 32))


def test_layout_and_note_do_not_change_semantics_but_change_document() -> None:
    before = StructureDocument.from_canvas(design_id=DESIGN_ID, document=canvas())
    changed = before.payload()
    changed["blocks"]["b1"].update(x=70, y=-20, note="移动", collapsed=True)
    changed["block_order"].reverse()
    changed["cursor"]["block"] += 1
    after = StructureDocument.model_validate(changed)
    assert before.semantic_checksum == after.semantic_checksum
    assert before.document_checksum != after.document_checksum
    changed["blocks"]["b2"]["configuration"] = {"reset_value": 3}
    semantic_change = StructureDocument.model_validate(changed)
    assert before.semantic_checksum != semantic_change.semantic_checksum


@pytest.mark.parametrize("fault", ["cycle", "unknown_parent", "multi_driver", "direction", "width", "endpoint",
                                  "scope", "id", "duplicate_order", "workflow", "nan", "port_name", "viewport"])
def test_structure_rejects_invalid_topology_and_transient_state(fault: str) -> None:
    payload = StructureDocument.from_canvas(design_id=DESIGN_ID, document=canvas()).payload()
    if fault == "cycle":
        payload["blocks"]["b1"]["parent_id"] = "b2"
        payload["blocks"]["b2"]["parent_id"] = "b1"
    elif fault == "unknown_parent":
        payload["blocks"]["b1"]["parent_id"] = "missing"
    elif fault == "multi_driver":
        payload["nets"]["n2"] = {**deepcopy(payload["nets"]["n1"]), "id": "n2"}
        payload["net_order"].append("n2")
    elif fault == "direction":
        payload["blocks"]["b1"]["ports"][0]["direction"] = "input"
    elif fault == "width":
        payload["blocks"]["b1"]["ports"][0]["width"] = 4
    elif fault == "endpoint":
        payload["nets"]["n1"]["to"]["port"] = "missing"
    elif fault == "scope":
        payload["blocks"]["b2"]["parent_id"] = "b1"
    elif fault == "id":
        payload["blocks"]["b1"]["id"] = "different"
    elif fault == "duplicate_order":
        payload["block_order"].append("b1")
    elif fault == "workflow":
        payload["blocks"]["b1"]["kind"] = "simulation"
    elif fault == "nan":
        payload["blocks"]["b1"]["configuration"] = {"x": float("nan")}
    elif fault == "port_name":
        payload["blocks"]["b1"]["ports"].append(
            {**payload["blocks"]["b1"]["ports"][0], "id": "unique"},
        )
    else:
        payload["viewport"] = {"x": 0, "y": 0, "k": 1}
    with pytest.raises(ValidationError):
        StructureDocument.model_validate(payload)


def test_absent_old_graph_is_not_current_graph_or_fabricated_empty_document() -> None:
    missing = StructureDocument.from_canvas(design_id=DESIGN_ID, document=None)
    empty = StructureDocument(design_id=DESIGN_ID)
    assert missing.presence == "legacy_absent" and missing.document_checksum != empty.document_checksum
    with pytest.raises(ValueError, match="schema"):
        StructureDocument.from_canvas(design_id=DESIGN_ID, document={"schema": 999})
    payload = canvas()
    payload["block_order"] = ["missing", "b2", "b2"]
    converted = StructureDocument.from_canvas(design_id=DESIGN_ID, document=payload)
    assert converted.block_order == ("b2", "b1")
    with pytest.raises(ValidationError):
        StructureDocument.model_validate({**converted.payload(), "presence": "legacy_absent"})


@pytest.mark.parametrize("fault", ["scope", "digest", "size", "order", "path", "text", "diagram", "schema"])
def test_source_manifest_rejects_bad_refs_and_legacy_mixing(tmp_path: Path, fault: str) -> None:
    source, _ = DraftArtifacts(ArtifactStore(tmp_path)).convert_legacy(draft())
    payload = source.payload()
    if fault == "scope":
        payload["files"][0]["artifact"]["run_id"] = "design-" + "a" * 32
    elif fault == "digest":
        payload["files"][0]["file_digest"] = "sha256:" + "0" * 64
    elif fault == "size":
        payload["files"][0]["size_bytes"] += 1
    elif fault == "order":
        payload["compile_order"] = [payload["compile_order"][0]]
    elif fault == "path":
        payload["files"][0]["path"] = "../bad.sv"
    elif fault == "text":
        payload["files"][0]["text"] = "untrusted source"
    elif fault == "diagram":
        payload["diagram"] = canvas()
    else:
        payload["schema"] = 3
    with pytest.raises(ValidationError):
        SourceDraft.model_validate(payload)


def test_empty_source_is_editable_but_not_committable() -> None:
    empty = SourceDraft(design_id=DESIGN_ID, top_module="blank",
                        design_configuration={"verification_package": "legacy"})
    assert empty.files == () and empty.compile_order == ()
    with pytest.raises(ValidationError):
        empty.source_identity(design_key="blank")


def test_tampered_source_is_not_accepted(tmp_path: Path) -> None:
    artifacts = ArtifactStore(tmp_path)
    objects = DraftArtifacts(artifacts)
    source, _ = objects.convert_legacy(draft())
    prepared = objects.prepare(source)
    ref = source.files[0].artifact
    artifacts.path_of(ref).write_bytes(b"tampered")
    with pytest.raises(ArtifactIntegrityError):
        objects.load(prepared)
    with pytest.raises(ArtifactNotFoundError):
        objects.prepare(source)


@pytest.mark.parametrize("fault", ["missing", "tampered"])
def test_generation_mapping_is_verified_and_divergence_is_preserved(tmp_path: Path, fault: str) -> None:
    artifacts = ArtifactStore(tmp_path)
    objects = DraftArtifacts(artifacts)
    source, structure = objects.convert_legacy(draft())
    mapping = artifacts.put_json(run_id=f"design-{DESIGN_ID}", name="mapping", payload={"regions": []},
                                 kind=ArtifactKind.REPORT)
    payload = source.payload()
    payload["generation"] = [{
        "path": source.files[0].path, "source_checksum": "sha256:" + "0" * 64,
        "structure_semantic_checksum": structure.semantic_checksum, "generator_version": "test@1",
        "mapping": mapping.model_dump(mode="json"),
    }]
    generated = SourceDraft.model_validate(payload)
    assert generated.divergent_files == (source.files[0].path,)
    assert generated.checksum != source.checksum
    prepared = objects.prepare(generated)
    assert objects.load(prepared).divergent_files == generated.divergent_files
    if fault == "tampered":
        artifacts.path_of(mapping).write_bytes(b"tampered")
        with pytest.raises(ArtifactIntegrityError):
            objects.load(prepared)
    else:
        # 引用合法但对应对象从未发布；不能被当成无映射而忽略。
        payload["generation"][0]["mapping"]["version"] += 100
        with pytest.raises(ArtifactNotFoundError):
            objects.prepare(SourceDraft.model_validate(payload))


def test_deep_hierarchy_uses_iterative_cycle_detection() -> None:
    blocks = {f"b{i}": {"id": f"b{i}", "name": f"n{i}", "kind": "logic",
                         "parent_id": f"b{i - 1}" if i else None} for i in range(2000)}
    graph = StructureDocument(design_id=DESIGN_ID, blocks=blocks, block_order=tuple(blocks))
    assert len(graph.blocks) == 2000
    payload = graph.payload()
    payload["blocks"]["b0"]["parent_id"] = "b1999"
    with pytest.raises(ValidationError, match="层级存在环"):
        StructureDocument.model_validate(payload)


def file_for(objects: DraftArtifacts, path: str, *, text: str = "module test; endmodule\r\n",
             role: str = "source") -> SourceFile:
    ref = objects.artifacts.put_bytes(run_id=f"design-{DESIGN_ID}", name="edited", data=text.encode("utf-8"),
                                      kind=ArtifactKind.RTL, filename=path.rsplit("/", 1)[-1])
    return SourceFile(path=path, role=role, artifact=ref, size_bytes=ref.size_bytes, file_digest=ref.checksum)


def test_file_edit_preserves_order_header_and_original_source(tmp_path: Path) -> None:
    objects = DraftArtifacts(ArtifactStore(tmp_path))
    source, _ = objects.convert_legacy(draft())
    checksum = source.checksum
    replacement = file_for(objects, "rtl/fifo.sv")
    edited = edited_source(source, replacement=replacement, path=replacement.path)
    assert edited.compile_order == source.compile_order and edited.include_dirs == source.include_dirs
    assert edited.files[2] == source.files[2] and source.checksum == checksum
    header = file_for(objects, "rtl/extra.svh", text="`define VALUE 3\n", role="header")
    added = edited_source(edited, replacement=header, path=header.path)
    assert added.compile_order == source.compile_order and len(added.files) == 4
    assert edited_source(added, replacement=None, path=header.path) == edited


def test_file_entry_removal_rename_and_blank_source(tmp_path: Path) -> None:
    objects = DraftArtifacts(ArtifactStore(tmp_path))
    source, _ = objects.convert_legacy(draft())
    with pytest.raises(InvalidRequestError, match="入口"):
        edited_source(source, replacement=None, path=source.entry_file)
    with pytest.raises(ResourceNotFoundError):
        edited_source(source, replacement=None, path="missing.sv")
    renamed = file_for(objects, "rtl/renamed.sv")
    changed = edited_source(source, replacement=renamed, path=source.entry_file, rename_to=renamed.path)
    assert changed.entry_file == renamed.path and changed.compile_order == ("rtl/fifo_pkg.sv", renamed.path)
    blank = SourceDraft(design_id=DESIGN_ID, top_module="test", design_configuration={"verification_package": "legacy"})
    first = edited_source(blank, replacement=renamed, path=renamed.path)
    assert first.entry_file == renamed.path and first.compile_order == (renamed.path,)
    assert edited_source(first, replacement=None, path=renamed.path) == blank


@pytest.mark.parametrize("path", ["RTL/fifo.sv", "rtl/fifo.sv/child.sv", "rtl", "rtl/FIFO_PKG.sv"])
def test_file_write_rejects_case_and_directory_collisions(tmp_path: Path, path: str) -> None:
    objects = DraftArtifacts(ArtifactStore(tmp_path))
    source, _ = objects.convert_legacy(draft())
    with pytest.raises((InvalidRequestError, ValidationError)):
        edited_source(source, replacement=file_for(objects, path), path=path)


def test_generated_file_edit_keeps_divergence_and_blocks_rename(tmp_path: Path) -> None:
    objects = DraftArtifacts(ArtifactStore(tmp_path))
    source, graph = objects.convert_legacy(draft())
    mapping = objects.artifacts.put_json(run_id=f"design-{DESIGN_ID}", name="mapping", payload={"regions": []})
    path = source.entry_file
    original = next(file for file in source.files if file.path == path)
    source = SourceDraft.model_validate({**source.payload(), "generation": [{
        "path": path, "source_checksum": original.file_digest, "structure_semantic_checksum": graph.semantic_checksum,
        "generator_version": "test@1", "mapping": mapping.model_dump(mode="json"),
    }]})
    modified = edited_source(source, replacement=file_for(objects, path), path=path)
    assert modified.generation == source.generation and modified.divergent_files == (path,)
    renamed = file_for(objects, "renamed.sv")
    with pytest.raises(InvalidRequestError, match="生成映射"):
        edited_source(modified, replacement=renamed, path=path, rename_to=renamed.path)


def test_structural_diff_separates_layout_semantics_and_legacy_absence() -> None:
    original = StructureDocument.from_canvas(design_id=DESIGN_ID, document=canvas())
    payload = original.payload()
    payload["blocks"]["b1"]["x"] += 40
    layout = structure_delta(original, StructureDocument.model_validate(payload))
    assert not layout.semantic_changed and layout.document_changed
    assert layout.blocks[0].id == "b1" and layout.blocks[0].fields[0].path == "/x"
    payload["blocks"]["b1"]["configuration"] = {"reset": 1}
    assert structure_delta(original, StructureDocument.model_validate(payload)).semantic_changed
    absent = StructureDocument.from_canvas(design_id=DESIGN_ID, document=None)
    lost = structure_delta(original, absent)
    assert lost.after_presence == "legacy_absent" and all(item.change == "removed" for item in lost.blocks)
    assert not structure_delta(original, original).document_changed


def test_configuration_delta_distinguishes_null_missing_and_escaped_keys() -> None:
    result = field_deltas({"a": None, "a/b": {"~": 1}, "order": [1, 2]},
                          {"b": None, "a/b": {"~": 2}, "order": [2, 1]})
    by_path = {item.path: item for item in result}
    assert by_path["/a"].before_exists and not by_path["/a"].after_exists
    assert not by_path["/b"].before_exists and by_path["/b"].after_exists
    assert by_path["/a~1b/~0"].after == 2 and by_path["/order"].after == [2, 1]


@pytest.mark.parametrize(("before", "after"), [("line\r\n", "line\n"), ("line", "line\n"), ("", "新增\n")])
def test_text_diff_keeps_original_line_endings(before: str, after: str) -> None:
    hunks, reason = text_hunks(before, after, 4096)
    assert reason is None and hunks
    assert any(line.startswith("+") and not line.startswith("+++") for line in hunks)


@pytest.mark.parametrize(("before", "after", "budget", "reason"), [
    ("a\x00", "b", 100, "binary"), ("a", "b", 1, "output_budget"),
    ("a\n" * 2001, "b\n" * 2001, 10000, "comparison_budget"),
    ("", "a\n" * 10001, 10000, "comparison_budget"),
])
def test_text_diff_limits_are_explicit(before: str, after: str, budget: int, reason: str) -> None:
    assert text_hunks(before, after, budget) == ((), reason)
