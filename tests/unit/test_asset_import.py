"""ZIP 导入解析与合并决策；安全拒绝与配额边界不触库。"""

import io
import struct
from pathlib import Path, PurePosixPath
from zipfile import ZIP_BZIP2, ZIP_DEFLATED, ZipFile, ZipInfo

import pytest

from app.design.asset_import import (
    MAX_IMPORT_ARCHIVE_BYTES,
    MAX_IMPORT_ENTRIES,
    _merge_files,
    _result_from_receipt,
    parse_archive,
)
from app.design.draft_assets import DraftArtifacts
from app.design.source_draft import SourceDraft, SourceFile
from app.errors import ArtifactIntegrityError, ConflictError, InvalidRequestError
from app.models.design_snapshot import text_digest
from app.models.enums import ArtifactKind
from app.models.rtl_bundle import MAX_BUNDLE_FILES, MAX_SOURCE_BYTES
from app.storage.artifact_store import ArtifactStore, sha256_of
from tests.unit.test_design_draft import DESIGN_ID, draft

TEXT = "module alu(input clk);\nendmodule\n"
MODIFIED = "module fifo(input clk, rst);\nendmodule\n"


def _zip(*entries: tuple[str, bytes], compress: int = ZIP_DEFLATED, mode: int | None = 0o100644,
         flags: int = 0) -> bytes:
    output = io.BytesIO()
    with ZipFile(output, "w") as archive:
        for name, data in entries:
            info = ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = compress
            if mode is not None:
                info.external_attr = mode << 16
            info.flag_bits |= flags
            archive.writestr(info, data)
    return output.getvalue()


def _patch_flags(data: bytes, flags: int) -> bytes:
    """stdlib 无法写出加密位：直接改写 local/central header 的 general purpose flag。"""
    out = bytearray(data)
    for signature, offset in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
        start = 0
        while True:
            index = out.find(signature, start)
            if index < 0:
                break
            struct.pack_into("<H", out, index + offset, flags)
            start = index + 4
    return bytes(out)


def _upload(objects: DraftArtifacts):
    def upload(item):
        ref = objects.artifacts.put_bytes(
            run_id=f"design-{DESIGN_ID}", name=f"source_{item.checksum[7:]}", data=item.text.encode("utf-8"),
            kind=ArtifactKind.RTL, filename=PurePosixPath(item.path).name,
        )
        return SourceFile(path=item.path, role=item.role, size_bytes=ref.size_bytes,
                          file_digest=ref.checksum, artifact=ref)

    return upload


def test_parse_orders_files_and_suggests_single_source() -> None:
    data = _zip(("rtl/z.sv", TEXT.encode()), ("rtl/a.svh", b"`define WIDTH 8\n"))
    plan = parse_archive(data)
    assert [item.path for item in plan.files] == ["rtl/a.svh", "rtl/z.sv"]
    assert [item.role for item in plan.files] == ["header", "source"]
    assert plan.entry_suggestion == "rtl/z.sv"
    assert plan.total_bytes == len(TEXT) + len("`define WIDTH 8\n")
    assert plan.archive_size == len(data) and plan.archive_checksum == sha256_of(data)
    assert parse_archive(data).projection() == plan.projection()


@pytest.mark.parametrize("entries", [
    [("../evil.sv", TEXT)],
    [("rtl\\evil.sv", TEXT)],
    [("/etc/evil.sv", TEXT)],
    [("docs/readme.txt", TEXT)],
    [("a.v", TEXT), ("A.v", TEXT)],
    [("rtl/", b"")],
    [("bad\x01name.sv", TEXT)],
    [],
])
def test_parse_rejects_unsafe_paths_names_and_empty_archives(entries: list) -> None:
    with pytest.raises(InvalidRequestError):
        parse_archive(_zip(*entries))


def test_parse_rejects_symlink_and_unsupported_compression() -> None:
    for kwargs in ({"mode": 0o120777}, {"compress": ZIP_BZIP2}):
        with pytest.raises(InvalidRequestError):
            parse_archive(_zip(("rtl/fifo.sv", TEXT), **kwargs))


def test_parse_rejects_encrypted_member_flag() -> None:
    with pytest.raises(InvalidRequestError, match="加密"):
        parse_archive(_patch_flags(_zip(("rtl/fifo.sv", TEXT)), 0x1))


def test_parse_enforces_member_archive_and_bundle_limits() -> None:
    with pytest.raises(InvalidRequestError, match="1 MiB"):
        parse_archive(_zip(("big.sv", b"x" * (MAX_SOURCE_BYTES + 1))))
    with pytest.raises(InvalidRequestError, match="40 MiB"):
        parse_archive(b"\x00" * (MAX_IMPORT_ARCHIVE_BYTES + 1))
    with pytest.raises(InvalidRequestError, match="512"):
        parse_archive(_zip(*[(f"dir/entry{i}", b"") for i in range(MAX_IMPORT_ENTRIES + 1)]))
    with pytest.raises(InvalidRequestError, match="32"):
        parse_archive(_zip(*[(f"f{i:02d}.sv", TEXT) for i in range(MAX_BUNDLE_FILES + 1)]))
    with pytest.raises(InvalidRequestError, match="UTF-8"):
        parse_archive(_zip(("rtl/fifo.sv", b"\xff\xfe bad")))


def test_merge_appends_files_and_keeps_valid_entry(tmp_path: Path) -> None:
    objects = DraftArtifacts(ArtifactStore(tmp_path))
    source, _ = objects.convert_legacy(draft())
    plan = parse_archive(_zip(("new/alu.sv", TEXT)))
    merged = _merge_files(source, plan, entry_file=None, overwrite=False, upload=_upload(objects))
    assert merged.entry_file == source.entry_file
    assert merged.compile_order == (*source.compile_order, "new/alu.sv")
    assert merged.include_dirs == source.include_dirs
    assert len(merged.files) == len(source.files) + 1 and merged.checksum != source.checksum


def test_merge_conflict_requires_explicit_overwrite_and_protects_generation(tmp_path: Path) -> None:
    objects = DraftArtifacts(ArtifactStore(tmp_path))
    source, structure = objects.convert_legacy(draft())
    target = source.entry_file
    plan = parse_archive(_zip((target, MODIFIED)))
    with pytest.raises(ConflictError):
        _merge_files(source, plan, entry_file=None, overwrite=False, upload=_upload(objects))
    replaced = _merge_files(source, plan, entry_file=None, overwrite=True, upload=_upload(objects))
    assert replaced.entry_file == target
    assert next(file for file in replaced.files if file.path == target).file_digest == text_digest(MODIFIED)
    mapping = objects.artifacts.put_json(run_id=f"design-{DESIGN_ID}", name="mapping", payload={"regions": []})
    generated = SourceDraft.model_validate({**source.payload(), "generation": [{
        "path": target, "source_checksum": next(file for file in source.files if file.path == target).file_digest,
        "structure_semantic_checksum": structure.semantic_checksum, "generator_version": "test@1",
        "mapping": mapping.model_dump(mode="json"),
    }]})
    with pytest.raises(InvalidRequestError, match="生成映射"):
        _merge_files(generated, plan, entry_file=None, overwrite=True, upload=_upload(objects))


def test_merge_replaces_casefold_conflicts_under_explicit_entry(tmp_path: Path) -> None:
    objects = DraftArtifacts(ArtifactStore(tmp_path))
    source, _ = objects.convert_legacy(draft())
    plan = parse_archive(_zip(("rtl/Fifo.sv", MODIFIED)))
    with pytest.raises(ConflictError):
        _merge_files(source, plan, entry_file=None, overwrite=False, upload=_upload(objects))
    with pytest.raises(InvalidRequestError, match="entry_file"):
        _merge_files(source, plan, entry_file=None, overwrite=True, upload=_upload(objects))
    replaced = _merge_files(source, plan, entry_file="rtl/Fifo.sv", overwrite=True, upload=_upload(objects))
    paths = [file.path for file in replaced.files]
    assert "rtl/fifo.sv" not in paths and "rtl/Fifo.sv" in paths and replaced.entry_file == "rtl/Fifo.sv"


def test_merge_blank_source_needs_entry_for_multiple_sources(tmp_path: Path) -> None:
    objects = DraftArtifacts(ArtifactStore(tmp_path))
    blank = SourceDraft(design_id=DESIGN_ID, top_module="fifo",
                        design_configuration={"verification_package": "legacy"})
    plan = parse_archive(_zip(("new/a.sv", TEXT), ("new/b.sv", TEXT)))
    with pytest.raises(InvalidRequestError, match="entry_file"):
        _merge_files(blank, plan, entry_file=None, overwrite=False, upload=_upload(objects))
    merged = _merge_files(blank, plan, entry_file="new/b.sv", overwrite=False, upload=_upload(objects))
    assert merged.entry_file == "new/b.sv" and merged.compile_order == ("new/a.sv", "new/b.sv")


def test_merge_rejects_unknown_entry(tmp_path: Path) -> None:
    objects = DraftArtifacts(ArtifactStore(tmp_path))
    source, _ = objects.convert_legacy(draft())
    plan = parse_archive(_zip(("new/alu.sv", TEXT)))
    with pytest.raises(InvalidRequestError, match="entry_file"):
        _merge_files(source, plan, entry_file="missing.sv", overwrite=False, upload=_upload(objects))


def test_receipt_replay_rejects_corrupt_payload() -> None:
    receipt = {"schema": 1, "import_id": "0" * 32, "design_id": DESIGN_ID, "applied": ["rtl/fifo.sv"],
               "source_version": 2, "source_checksum": "sha256:" + "1" * 64}
    result = _result_from_receipt(receipt)
    assert result.applied == ("rtl/fifo.sv",) and result.source_version == 2
    with pytest.raises(ArtifactIntegrityError):
        _result_from_receipt({**receipt, "schema": 2})
    with pytest.raises(ArtifactIntegrityError):
        _result_from_receipt({**receipt, "applied": "rtl/fifo.sv"})
    with pytest.raises(ArtifactIntegrityError):
        _result_from_receipt({key: value for key, value in receipt.items() if key != "applied"})
