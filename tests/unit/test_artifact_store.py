"""Artifact Store 的真实读写/版本/完整性测试。"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.errors import ArtifactIntegrityError, ArtifactNameError, ArtifactNotFoundError
from app.models.enums import ArtifactKind
from app.storage.artifact_store import ArtifactStore, sha256_of


def test_put_bytes_creates_version_one_and_matching_checksum(store: ArtifactStore, run_id: str):
    payload = b"module fifo; endmodule\n"
    ref = store.put_bytes(
        run_id=run_id, name="fifo_v1", data=payload, kind=ArtifactKind.RTL, filename="fifo.v"
    )

    assert ref.version == 1
    assert ref.checksum == sha256_of(payload)
    assert ref.size_bytes == len(payload)
    assert ref.uri == f"artifact://{run_id}/fifo_v1/v1/fifo.v"
    assert store.path_of(ref).read_bytes() == payload
    assert store.read_bytes(ref) == payload


def test_second_write_creates_new_version_and_keeps_history(store: ArtifactStore, run_id: str):
    first = store.put_text(
        run_id=run_id, name="rtl", text="v1", kind=ArtifactKind.RTL, filename="fifo.v"
    )
    second = store.put_text(
        run_id=run_id, name="rtl", text="v2", kind=ArtifactKind.RTL, filename="fifo.v"
    )

    assert (first.version, second.version) == (1, 2)
    assert store.read_text(first) == "v1"  # 失败版本保留，不覆盖历史（红线 6）
    assert store.read_text(second) == "v2"
    assert [ref.version for ref in store.versions(run_id, "rtl")] == [1, 2]
    assert store.latest(run_id, "rtl") == second


def test_identical_content_is_marked_duplicate_but_still_new_version(
    store: ArtifactStore, run_id: str
):
    first = store.put_text(
        run_id=run_id, name="log", text="same", kind=ArtifactKind.LOG, filename="run.log"
    )
    second = store.put_text(
        run_id=run_id, name="log", text="same", kind=ArtifactKind.LOG, filename="run.log"
    )

    assert first.duplicate_of is None
    assert second.version == 2
    assert second.duplicate_of == 1


def test_tampered_file_is_detected(store: ArtifactStore, run_id: str):
    ref = store.put_text(
        run_id=run_id, name="results", text="<results/>", kind=ArtifactKind.RESULTS_XML,
        filename="results.xml",
    )
    store.path_of(ref).write_text("<results><testcase/></results>", encoding="utf-8")

    with pytest.raises(ArtifactIntegrityError) as excinfo:
        store.read_bytes(ref)
    assert excinfo.value.code == "ARTIFACT_INTEGRITY_ERROR"


@pytest.mark.parametrize("bad_name", ["../escape", "a/b", "", "..", ".hidden"])
def test_invalid_names_are_rejected(store: ArtifactStore, run_id: str, bad_name: str):
    with pytest.raises(ArtifactNameError):
        store.put_text(
            run_id=run_id, name=bad_name, text="x", kind=ArtifactKind.LOG, filename="x.log"
        )


def test_missing_artifact_raises_not_found(store: ArtifactStore, run_id: str):
    ref = store.put_text(
        run_id=run_id, name="tmp", text="x", kind=ArtifactKind.LOG, filename="x.log"
    )
    store.path_of(ref).unlink()

    with pytest.raises(ArtifactNotFoundError):
        store.read_bytes(ref)


def test_put_file_reads_from_disk(store: ArtifactStore, run_id: str, tmp_path: Path):
    source = tmp_path / "fifo.sv"
    source.write_text("module fifo; endmodule\n", encoding="utf-8")

    ref = store.put_file(run_id=run_id, name="fifo_rtl", source=source, kind=ArtifactKind.RTL)

    assert ref.filename == "fifo.sv"
    assert ref.media_type == "text/x-systemverilog"
    assert store.read_text(ref).startswith("module fifo")


def test_manifest_lists_every_artifact_of_run(store: ArtifactStore, run_id: str):
    store.put_text(run_id=run_id, name="a", text="1", kind=ArtifactKind.LOG, filename="a.log")
    store.put_text(run_id=run_id, name="b", text="2", kind=ArtifactKind.LOG, filename="b.log")
    store.put_text(run_id=run_id, name="b", text="3", kind=ArtifactKind.LOG, filename="b.log")

    manifest = store.manifest(run_id)

    assert [(ref.name, ref.version) for ref in manifest] == [("a", 1), ("b", 1), ("b", 2)]
    assert store.iter_runs() == [run_id]


def test_metadata_roundtrip_preserves_reference(store: ArtifactStore, run_id: str):
    ref = store.put_json(
        run_id=run_id, name="env", payload={"verilator": "NOT_INSTALLED"}
    )
    reloaded = store.versions(run_id, "env")[0]

    assert reloaded == ref
    assert reloaded.checksum == ref.checksum
