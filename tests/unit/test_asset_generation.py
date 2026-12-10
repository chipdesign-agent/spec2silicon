"""结构图生成：转换拒绝边界、合并 divergence 语义与回执校验。

服务编排（preview/apply 的 DB 事务与幂等回执）由真实 MySQL/MinIO 集成测试覆盖；
本文件只验证"能从模型直接判定"的行为，不触库（本地 ArtifactStore 除外）。
"""

from __future__ import annotations

from pathlib import PurePosixPath

import pytest

from app.design.asset_generation import (
    GENERATOR_VERSION,
    GenerationFile,
    GenerationFileSpec,
    GenerationPlan,
    _conflicts,
    _merge_generation,
    _result_from_receipt,
    _warnings,
    structure_to_request,
)
from app.design.draft_assets import DraftArtifacts
from app.design.source_draft import SourceDraft
from app.design.structure import StructureDocument
from app.errors import ArtifactIntegrityError, ConflictError, InvalidRequestError
from app.models.design_snapshot import text_digest
from app.models.enums import ArtifactKind
from app.storage.artifact_store import ArtifactStore
from tests.unit.test_design_draft import DESIGN_ID, draft

TEXT = ("module fifo(\n  input  logic       clk,\n  input  logic       rst,\n"
        "  input  logic [7:0] din,\n  output logic [7:0] dout\n);\n"
        "  always_ff @(posedge clk) begin\n    if (rst) dout <= '0;\n"
        "    else     dout <= din;\n  end\nendmodule\n")
MODIFIED = TEXT.replace("dout <= din;", "dout <= ~din;")
SEMANTIC = "sha256:" + "2" * 64


def _structure(**overrides: object) -> StructureDocument:
    blocks = {
        "b-clk": {"id": "b-clk", "name": "clk", "kind": "io", "width": 1, "io_direction": "input",
                  "ports": [{"id": "p0", "name": "clk", "direction": "output", "width": 1}]},
        "b-rst": {"id": "b-rst", "name": "rst", "kind": "io", "width": 1, "io_direction": "input",
                  "ports": [{"id": "p0", "name": "rst", "direction": "output", "width": 1}]},
        "b-din": {"id": "b-din", "name": "din", "kind": "io", "width": 8, "io_direction": "input",
                  "ports": [{"id": "p0", "name": "din", "direction": "output", "width": 8}]},
        "b-dout": {"id": "b-dout", "name": "dout", "kind": "io", "width": 8, "io_direction": "output",
                   "ports": [{"id": "p0", "name": "dout", "direction": "input", "width": 8}]},
        "b-reg": {"id": "b-reg", "name": "out_reg", "kind": "register", "width": 8,
                  "ports": [{"id": "p0", "name": "d", "direction": "input", "width": 8},
                            {"id": "p1", "name": "q", "direction": "output", "width": 8},
                            {"id": "p2", "name": "clk", "direction": "input", "width": 1}]},
    }
    nets = {
        "n1": {"id": "n1", "from": {"block": "b-din", "port": "p0"}, "to": {"block": "b-reg", "port": "p0"}},
        "n2": {"id": "n2", "from": {"block": "b-reg", "port": "p1"}, "to": {"block": "b-dout", "port": "p0"}},
        "n3": {"id": "n3", "from": {"block": "b-clk", "port": "p0"}, "to": {"block": "b-reg", "port": "p2"}},
    }
    payload: dict[str, object] = {
        "schema": "rtl-structure@1", "design_id": DESIGN_ID, "blocks": blocks, "nets": nets,
        "block_order": ["b-clk", "b-rst", "b-din", "b-dout", "b-reg"], "net_order": ["n1", "n2", "n3"],
    }
    payload.update(overrides)
    return StructureDocument.model_validate(payload)


def _candidate(objects: DraftArtifacts, path: str, text: str, semantic: str = SEMANTIC) -> GenerationFile:
    data = text.encode("utf-8")
    checksum = text_digest(text)
    file_ref = objects.artifacts.put_bytes(
        run_id=f"design-{DESIGN_ID}", name=f"generated_{checksum[7:]}", data=data,
        kind=ArtifactKind.RTL, filename=PurePosixPath(path).name,
    )
    mapping_ref = objects.artifacts.put_json(
        run_id=f"design-{DESIGN_ID}", name=f"genmap_{checksum[7:]}",
        payload={"schema": 1, "generator_version": GENERATOR_VERSION, "path": path,
                 "file_checksum": checksum, "structure_semantic_checksum": semantic},
    )
    return GenerationFile(path=path, role="source", text=text, checksum=checksum,
                          size_bytes=len(data), file_ref=file_ref, mapping_ref=mapping_ref)


def _plan(*files: GenerationFileSpec) -> GenerationPlan:
    return GenerationPlan(
        generator_version=GENERATOR_VERSION, structure_version=1,
        structure_checksum="sha256:" + "1" * 64, structure_semantic_checksum=SEMANTIC,
        source_version=1, source_checksum="sha256:" + "3" * 64,
        entry_suggestion=files[0].path if len(files) == 1 else None,
        total_bytes=sum(item.size_bytes for item in files),
        checks=(), warnings=(), provenance="injected（非真实模型）", model=None, mode="scripted",
        spec_source="registry", spec_digest=None, attempts=1, files=files,
    )


def _spec(candidate: GenerationFile) -> GenerationFileSpec:
    return GenerationFileSpec(path=candidate.path, role=candidate.role, checksum=candidate.checksum,
                              size_bytes=candidate.size_bytes, file_ref=candidate.file_ref,
                              mapping_ref=candidate.mapping_ref)


# ------------------------------------------------------------------ 结构 → 生成请求


def test_structure_to_request_maps_ids_and_keeps_io_direction() -> None:
    request = structure_to_request(_structure(), design_key="fifo", top_module="fifo",
                                   requirement="Register the input with a synchronous reset.")
    assert [block.id for block in request.blocks] == ["b0", "b1", "b2", "b3", "b4"]
    assert [block.io_direction for block in request.blocks[:4]] == ["input", "input", "input", "output"]
    assert request.blocks[4].kind == "register" and request.blocks[4].width == 8
    assert [port.id for port in request.blocks[4].ports] == ["p0", "p1", "p2"]
    assert [(net.from_module, net.from_port, net.to_module, net.to_port) for net in request.nets] == [
        ("b2", "p0", "b4", "p0"), ("b4", "p1", "b3", "p0"), ("b0", "p0", "b4", "p2"),
    ]


def _with_reg(**changes: object) -> StructureDocument:
    """在基础文档上修改 b-reg 块（JSON payload 层操作，避免模型/dict 类型混淆）。"""
    payload = _structure().payload()
    payload["blocks"]["b-reg"] = {**payload["blocks"]["b-reg"], **changes}
    return StructureDocument.model_validate(payload)


def _hierarchical() -> StructureDocument:
    """合法层级文档：连线两端都是同一父块下的子块；生成器必须显式拒绝层级。"""
    payload = {
        "schema": "rtl-structure@1", "design_id": DESIGN_ID,
        "blocks": {
            "b-parent": {"id": "b-parent", "name": "parent", "kind": "logic", "width": 1,
                         "ports": [{"id": "p0", "name": "clk", "direction": "input", "width": 1}]},
            "b-child1": {"id": "b-child1", "name": "child1", "kind": "logic", "width": 1,
                         "parent_id": "b-parent",
                         "ports": [{"id": "p0", "name": "a", "direction": "output", "width": 1}]},
            "b-child2": {"id": "b-child2", "name": "child2", "kind": "logic", "width": 1,
                         "parent_id": "b-parent",
                         "ports": [{"id": "p0", "name": "y", "direction": "input", "width": 1}]},
        },
        "nets": {"n1": {"id": "n1", "scope_id": "b-parent",
                        "from": {"block": "b-child1", "port": "p0"},
                        "to": {"block": "b-child2", "port": "p0"}}},
        "block_order": ["b-parent", "b-child1", "b-child2"], "net_order": ["n1"],
    }
    return StructureDocument.model_validate(payload)


def _with_reg_detached(**changes: object) -> StructureDocument:
    """b-reg 块变体并清空连线：端口被改后原连线不再满足模型一致性，须脱离连线触达服务层检查。"""
    payload = _structure().payload()
    payload["blocks"]["b-reg"] = {**payload["blocks"]["b-reg"], **changes}
    payload["nets"] = {}
    payload["net_order"] = []
    return StructureDocument.model_validate(payload)


def test_structure_to_request_rejects_unsupported_semantics() -> None:
    external = _structure(**{"blocks": {"ext": {
        "id": "ext", "name": "ext", "kind": "external", "width": 1,
        "ports": [{"id": "p0", "name": "x", "direction": "input", "width": 1}],
        "external_source": {"path": "rtl/ext.sv", "checksum": "sha256:" + "4" * 64, "module": "ext"},
    }}, "nets": {}, "block_order": ["ext"], "net_order": []})
    with pytest.raises(InvalidRequestError, match="外部块"):
        structure_to_request(external, design_key="k", top_module="t", requirement="需求文本占位内容")

    with pytest.raises(InvalidRequestError, match="层级"):
        structure_to_request(_hierarchical(), design_key="k", top_module="t",
                             requirement="需求文本占位内容")

    with pytest.raises(InvalidRequestError, match="inout"):
        structure_to_request(
            _with_reg_detached(ports=[{"id": "p0", "name": "d", "direction": "inout", "width": 8}]),
            design_key="k", top_module="t", requirement="需求文本占位内容")

    with pytest.raises(InvalidRequestError, match="1024"):
        structure_to_request(
            _with_reg_detached(ports=[{"id": "p0", "name": "d", "direction": "input", "width": 2000}]),
            design_key="k", top_module="t", requirement="需求文本占位内容")

    with pytest.raises(InvalidRequestError, match="端口"):
        structure_to_request(_with_reg_detached(ports=[]), design_key="k", top_module="t",
                             requirement="需求文本占位内容")


def test_structure_to_request_rejects_empty_canvas() -> None:
    empty = StructureDocument(design_id=DESIGN_ID)
    with pytest.raises(InvalidRequestError, match="为空"):
        structure_to_request(empty, design_key="k", top_module="t", requirement="需求文本占位内容")
    legacy = StructureDocument.model_validate({"design_id": DESIGN_ID, "presence": "legacy_absent"})
    with pytest.raises(InvalidRequestError, match="为空"):
        structure_to_request(legacy, design_key="k", top_module="t", requirement="需求文本占位内容")


# ------------------------------------------------------------------ 合并与 divergence


def test_merge_applies_new_candidate_and_records_binding(tmp_path: PurePosixPath) -> None:
    objects = DraftArtifacts(ArtifactStore(tmp_path))
    source, structure = objects.convert_legacy(draft())
    candidate = _candidate(objects, "rtl/gen_top.sv", TEXT, structure.semantic_checksum)
    plan = _plan(_spec(candidate))
    document, replaced, divergent = _merge_generation(source, plan, {"rtl/gen_top.sv": candidate},
                                                      entry_file=None, overwrite=False)
    assert replaced == () and divergent == () and document.divergent_files == ()
    assert len(document.files) == len(source.files) + 1
    assert document.entry_file == source.entry_file
    binding = document.generation[0]
    assert binding.path == "rtl/gen_top.sv"
    assert binding.source_checksum == candidate.checksum
    assert binding.structure_semantic_checksum == plan.structure_semantic_checksum
    assert binding.generator_version == GENERATOR_VERSION
    assert binding.mapping == candidate.mapping_ref


def test_merge_conflict_requires_overwrite_and_reports_divergence(tmp_path: PurePosixPath) -> None:
    objects = DraftArtifacts(ArtifactStore(tmp_path))
    source, structure = objects.convert_legacy(draft())
    target = source.entry_file
    candidate = _candidate(objects, target, MODIFIED, structure.semantic_checksum)
    plan = _plan(_spec(candidate))
    with pytest.raises(ConflictError):
        _merge_generation(source, plan, {target: candidate}, entry_file=None, overwrite=False)
    document, replaced, divergent = _merge_generation(source, plan, {target: candidate},
                                                      entry_file=None, overwrite=True)
    assert replaced == (target,) and divergent == ()
    assert next(file for file in document.files if file.path == target).file_digest == candidate.checksum

    # 生成区被人工修改（binding 仍指向生成时的旧摘要）→ divergence；显式 overwrite 才能覆盖并标记。
    generated = SourceDraft.model_validate({**source.payload(), "generation": [{
        "path": target, "source_checksum": "sha256:" + "9" * 64,
        "structure_semantic_checksum": structure.semantic_checksum, "generator_version": "test@1",
        "mapping": candidate.mapping_ref.model_dump(mode="json"),
    }]})
    assert generated.divergent_files == (target,)
    with pytest.raises(ConflictError):
        _merge_generation(generated, plan, {target: candidate}, entry_file=None, overwrite=False)
    _, replaced, divergent = _merge_generation(generated, plan, {target: candidate},
                                               entry_file=None, overwrite=True)
    assert replaced == (target,) and divergent == (target,)


def test_merge_blank_source_auto_entry_and_multi_source_needs_entry(tmp_path: PurePosixPath) -> None:
    objects = DraftArtifacts(ArtifactStore(tmp_path))
    blank = SourceDraft(design_id=DESIGN_ID, top_module="fifo",
                        design_configuration={"verification_package": "legacy"})
    first = _candidate(objects, "gen/a.sv", TEXT)
    document, replaced, divergent = _merge_generation(
        blank, _plan(_spec(first)), {"gen/a.sv": first}, entry_file=None, overwrite=False)
    assert document.entry_file == "gen/a.sv" and replaced == () and divergent == ()

    second = _candidate(objects, "gen/b.sv", MODIFIED)
    plan = _plan(_spec(first), _spec(second))
    with pytest.raises(InvalidRequestError, match="entry_file"):
        _merge_generation(blank, plan, {"gen/a.sv": first, "gen/b.sv": second},
                          entry_file=None, overwrite=False)
    document = _merge_generation(blank, plan, {"gen/a.sv": first, "gen/b.sv": second},
                                 entry_file="gen/b.sv", overwrite=False)[0]
    assert document.entry_file == "gen/b.sv" and document.compile_order == ("gen/a.sv", "gen/b.sv")


def test_merge_rejects_unknown_entry(tmp_path: PurePosixPath) -> None:
    objects = DraftArtifacts(ArtifactStore(tmp_path))
    source, _ = objects.convert_legacy(draft())
    candidate = _candidate(objects, "rtl/gen_top.sv", TEXT)
    with pytest.raises(InvalidRequestError, match="entry_file"):
        _merge_generation(source, _plan(_spec(candidate)), {"rtl/gen_top.sv": candidate},
                          entry_file="gen/ghost.sv", overwrite=False)


# ------------------------------------------------------------------ 冲突与警告投影


def test_conflicts_and_warnings_report_divergence(tmp_path: PurePosixPath) -> None:
    objects = DraftArtifacts(ArtifactStore(tmp_path))
    source, structure = objects.convert_legacy(draft())
    target = source.entry_file
    candidate = _candidate(objects, target, MODIFIED, structure.semantic_checksum)
    plan = _plan(_spec(candidate))
    assert _conflicts(plan, source) == (target,)
    clean = _warnings(plan, source)
    assert any("overwrite" in item for item in clean)
    assert not any("divergence" in item for item in clean)

    # binding 声称文件应为生成时的摘要，但当前文件已被人工改成别的 → divergence 警告。
    hand_edited = SourceDraft.model_validate({**source.payload(), "generation": [{
        "path": target, "source_checksum": "sha256:" + "9" * 64,
        "structure_semantic_checksum": structure.semantic_checksum, "generator_version": "test@1",
        "mapping": candidate.mapping_ref.model_dump(mode="json"),
    }]})
    assert hand_edited.divergent_files == (target,)
    assert _conflicts(plan, hand_edited) == (target,)
    assert any("divergence" in item for item in _warnings(plan, hand_edited))


# ------------------------------------------------------------------ 回执校验


def test_result_from_receipt_accepts_valid_and_rejects_corruption() -> None:
    result = _result_from_receipt({"schema": 1, "generation_id": "g" * 32, "design_id": DESIGN_ID,
                                   "applied": ["rtl/top.sv"], "replaced": ["rtl/old.sv"],
                                   "divergent": ["rtl/old.sv"],
                                   "source_version": 2, "source_checksum": "sha256:" + "5" * 64})
    assert result.applied == ("rtl/top.sv",) and result.replaced == ("rtl/old.sv",)
    assert result.divergent == ("rtl/old.sv",) and result.source_version == 2
    for receipt in (
        {"schema": 2, "applied": [], "replaced": [], "divergent": [],
         "source_version": 2, "source_checksum": "sha256:" + "5" * 64},
        {"schema": 1, "applied": "rtl/top.sv", "replaced": [], "divergent": [],
         "source_version": 2, "source_checksum": "sha256:" + "5" * 64},
        {"schema": 1, "applied": ["rtl/top.sv"], "replaced": [], "divergent": []},
        {"schema": 1, "applied": ["rtl/top.sv"], "replaced": [], "divergent": [], "source_version": 2},
    ):
        with pytest.raises(ArtifactIntegrityError):
            _result_from_receipt(receipt)  # type: ignore[arg-type]
