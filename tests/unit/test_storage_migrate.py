"""迁移工具（本地缓存 → MinIO + MySQL）的单元测试：只打桩，不连真实容器。

真实容器的验收走 ``make storage-it`` / ``scripts/storage_selftest.py``。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.errors import ArtifactIntegrityError, ConfigurationError
from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind
from app.storage.artifact_store import ArtifactStore
from app.storage.migrate import import_local, iter_local, verify

RUN_ID = "run-20260101-abcd"


class FakeBackend:
    name = "fake-minio"

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.puts = 0

    def put(self, key: str, data: bytes, *, media_type: str) -> None:
        self.puts += 1
        self.objects[key] = data

    def get(self, key: str) -> bytes:
        if key not in self.objects:
            raise AssertionError(f"missing object {key}")
        return self.objects[key]

    def exists(self, key: str) -> bool:
        return key in self.objects

    def list_prefix(self, prefix: str) -> list[tuple[str, int]]:
        return [
            (key, len(data)) for key, data in self.objects.items() if key.startswith(prefix)
        ]

    def probe(self) -> dict[str, object]:
        return {"available": True}


class FakeIndex:
    name = "fake-mysql"

    def __init__(self) -> None:
        self.rows: dict[tuple[str, str, int], ArtifactRef] = {}

    def record(self, ref: ArtifactRef) -> None:
        key = (ref.run_id, ref.name, ref.version)
        existing = self.rows.get(key)
        if existing is not None:
            if existing.checksum == ref.checksum:
                return
            raise ArtifactIntegrityError("同一版本已存在且内容不同", uri=ref.uri)
        self.rows[key] = ref

    def get(self, run_id: str, name: str, version: int) -> ArtifactRef | None:
        return self.rows.get((run_id, name, version))

    def versions(self, run_id: str, name: str) -> list[ArtifactRef]:
        return sorted(
            (ref for (rid, nm, _), ref in self.rows.items() if rid == run_id and nm == name),
            key=lambda ref: ref.version,
        )

    def list_run(self, run_id: str) -> list[ArtifactRef]:
        return sorted(
            (ref for (rid, _, _), ref in self.rows.items() if rid == run_id),
            key=lambda ref: (ref.name, ref.version),
        )

    def list_runs(self) -> list[str]:
        return sorted({rid for (rid, _, _) in self.rows})

    def count(self) -> int:
        return len(self.rows)


def _seeded(tmp_path: Path) -> tuple[Path, FakeBackend, FakeIndex, ArtifactStore]:
    """先写本地目录（纯本地 store），再挂上远程后端，模拟历史产物现状。"""
    root = tmp_path / "artifacts"
    local = ArtifactStore(root)
    local.put_bytes(run_id=RUN_ID, name="rtl", data=b"module m; endmodule", kind=ArtifactKind.RTL)
    local.put_text(run_id=RUN_ID, name="log", text="hello\n", kind=ArtifactKind.LOG)
    backend, index = FakeBackend(), FakeIndex()
    remote = ArtifactStore(root, backend=backend, index=index)
    return root, backend, index, remote


def _version_dirs(root: Path) -> list[Path]:
    return sorted(path for path in root.rglob("v*") if path.is_dir())


def test_import_local_uploads_bytes_and_records_index(tmp_path: Path):
    root, backend, index, remote = _seeded(tmp_path)

    report = import_local(remote, root)

    assert report.ok, report.problems
    assert (report.scanned, report.uploaded, report.indexed) == (2, 2, 2)
    assert report.purged == 0
    assert index.count() == 2
    for ref in index.list_run(RUN_ID):
        assert backend.objects[ref.relative_path] == remote.read_bytes(ref)
        assert f"{ref.run_id}/{ref.name}/v{ref.version:04d}/meta.json" in backend.objects
    # 默认不删本地：历史文件保留到调用方显式要求。
    assert len(_version_dirs(root)) == 2


def test_import_local_dry_run_writes_nothing(tmp_path: Path):
    root, backend, index, remote = _seeded(tmp_path)

    report = import_local(remote, root, dry_run=True)

    assert report.ok, report.problems
    assert (report.scanned, report.uploaded, report.indexed) == (2, 0, 0)
    assert backend.objects == {}
    assert index.count() == 0
    assert len(_version_dirs(root)) == 2


def test_import_local_refuses_to_overwrite_divergent_object(tmp_path: Path):
    root, backend, index, remote = _seeded(tmp_path)
    # 导入前索引还是空的，引用要从本地 meta.json 读。
    ref = ArtifactStore(root).latest(RUN_ID, "rtl")
    assert ref is not None
    backend.objects[ref.relative_path] = b"different bytes"

    report = import_local(remote, root)

    assert report.ok is False
    assert any("拒绝覆盖" in problem for problem in report.problems)
    assert index.get(ref.run_id, ref.name, ref.version) is None
    # 未被拒绝的那条仍然导入成功。
    assert index.count() == 1


def test_import_local_purges_cache_only_after_clean_run(tmp_path: Path):
    root, _backend, _index, remote = _seeded(tmp_path)
    ref = ArtifactStore(root).latest(RUN_ID, "log")
    assert ref is not None
    (root / ref.relative_path).write_bytes(b"tampered")

    report = import_local(remote, root, purge_local=True)

    assert report.ok is False
    assert report.purged == 0
    assert len(_version_dirs(root)) >= 1  # 有问题就一律保留本地文件


def test_import_local_purge_keeps_bytes_in_minio_and_mysql(tmp_path: Path):
    root, _, index, remote = _seeded(tmp_path)

    report = import_local(remote, root, purge_local=True)
    imported = remote.manifest(RUN_ID)
    refs = {ref.name: ref for ref in imported}

    assert report.ok, report.problems
    assert report.purged == 2
    assert _version_dirs(root) == []
    assert index.count() == 2
    # 本地缓存删掉后仍能从 MinIO 回源，且字节与索引一致。
    assert remote.read_bytes(refs["rtl"]) == b"module m; endmodule"
    assert remote.read_bytes(refs["log"]) == b"hello\n"


def test_import_local_requires_remote_store(tmp_path: Path):
    root = tmp_path / "artifacts"
    ArtifactStore(root).put_bytes(
        run_id=RUN_ID, name="rtl", data=b"x", kind=ArtifactKind.RTL
    )

    with pytest.raises(ConfigurationError):
        import_local(ArtifactStore(root), root)


def test_verify_flags_missing_index_row(tmp_path: Path):
    root, _, index, remote = _seeded(tmp_path)
    import_local(remote, root)
    ref = remote.latest(RUN_ID, "rtl")
    assert ref is not None
    index.rows.pop((ref.run_id, ref.name, ref.version))

    report = verify(remote, root)

    assert report.ok is False
    assert any("MySQL 索引缺少该版本" in problem for problem in report.problems)


def test_iter_local_reports_missing_meta_without_guessing(tmp_path: Path):
    root = tmp_path / "artifacts"
    version_dir = root / RUN_ID / "rtl" / "v0001"
    version_dir.mkdir(parents=True)
    (version_dir / "rtl.sv").write_text("module m; endmodule", "utf-8")
    problems: list[str] = []

    assert list(iter_local(root, problems)) == []
    assert len(problems) == 1 and "meta.json" in problems[0]
