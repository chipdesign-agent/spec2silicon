"""统一证据上传隔离、原子重放和回源检查。"""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from threading import Lock

import pytest
from pydantic import ValidationError

from app.errors import ArtifactIntegrityError, ConfigurationError
from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind
from app.security.scope import ResourceScope
from app.storage.artifact_store import ArtifactStore, sha256_of
from app.storage.unified_artifacts import (
    MANIFEST_FILENAME,
    MANIFEST_NAME,
    AttemptNamespace,
    RunManifestObject,
    StagedArtifact,
    UnifiedArtifactBytes,
)


@dataclass
class MemoryBucket:
    name = "fake-minio"
    objects: dict[str, bytes] = field(default_factory=dict)
    lock: Lock = field(default_factory=Lock)
    created: int = 0

    def put_if_absent(self, key: str, data: bytes, *, media_type: str) -> bool:
        with self.lock:
            if key in self.objects:
                return False
            self.objects[key] = data
            self.created += 1
            return True

    def put(self, key: str, data: bytes, *, media_type: str) -> None:
        raise AssertionError("隔离候选禁止普通 PUT")

    def get(self, key: str) -> bytes:
        return self.objects[key]

    def list_prefix(self, prefix: str) -> list[tuple[str, int]]:
        return [(key, len(value)) for key, value in self.objects.items() if key.startswith(prefix)]


class EmptyIndex:
    def list_run(self, run_id: str) -> list[ArtifactRef]:
        return []

    def record(self, ref: ArtifactRef) -> None:
        raise AssertionError("暂存对象不能写入通用索引")


def _attempt(fence: int = 1, owner: str = "user:a") -> AttemptNamespace:
    return AttemptNamespace(
        scope=ResourceScope(level="workspace", tenant="t", project="p", workspace="w", owner=owner),
        run_id="1" * 32, job_id="2" * 32, attempt_id="3" * 32, fence=fence,
    )


def _stage(store: UnifiedArtifactBytes, attempt: AttemptNamespace, data: bytes = b"fixture") -> StagedArtifact:
    return store.stage(attempt=attempt, name="report", filename="meta.json", kind=ArtifactKind.REPORT, data=data)


def test_candidates_never_enter_generic_cache_or_rebuilt_index(tmp_path: Path) -> None:
    bucket = MemoryBucket()
    artifacts = ArtifactStore(tmp_path, backend=bucket, index=EmptyIndex())
    store = UnifiedArtifactBytes(artifacts)
    ref = _stage(store, _attempt())
    assert store.read_verified(ref) == b"fixture"
    assert artifacts.rebuild_all_indexes() == {}
    assert artifacts.rebuild_index(ref.attempt.run_id) == 0
    assert artifacts.manifest(ref.attempt.run_id) == []
    assert list(tmp_path.iterdir()) == []


def test_concurrent_replay_and_namespace_separation(tmp_path: Path) -> None:
    bucket = MemoryBucket()
    store = UnifiedArtifactBytes(ArtifactStore(tmp_path, backend=bucket))
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: _stage(store, _attempt()), range(8)))
    assert bucket.created == 1
    assert all(item == results[0] for item in results)
    distinct = [results[0], _stage(store, _attempt(2)), _stage(store, _attempt(owner="user:b")),
                _stage(store, _attempt(), b"other")]
    assert len({item.object_key for item in distinct}) == 4
    assert [item.version for item in distinct] == [1, 2, 1, 1]


def test_corrupt_existing_object_is_not_replaced(tmp_path: Path) -> None:
    bucket = MemoryBucket()
    store = UnifiedArtifactBytes(ArtifactStore(tmp_path, backend=bucket))
    ref = _stage(store, _attempt())
    bucket.objects[ref.object_key] = b"changed"
    with pytest.raises(ArtifactIntegrityError):
        _stage(store, _attempt())
    assert bucket.get(ref.object_key) == b"changed"
    with pytest.raises(ArtifactIntegrityError):
        store.read_verified(ref)


def test_no_local_fallback_or_path_injection(tmp_path: Path) -> None:
    with pytest.raises(ConfigurationError):
        UnifiedArtifactBytes(ArtifactStore(tmp_path))
    bucket = MemoryBucket()
    store = UnifiedArtifactBytes(ArtifactStore(tmp_path, backend=bucket))
    with pytest.raises(ValidationError):
        store.stage(attempt=_attempt(), name="report", filename="../x", kind=ArtifactKind.REPORT, data=b"test")
    assert not bucket.objects


def test_run_manifest_is_content_addressed_and_outside_generic_index(tmp_path: Path) -> None:
    bucket = MemoryBucket()
    artifacts = ArtifactStore(tmp_path, backend=bucket, index=EmptyIndex())
    store = UnifiedArtifactBytes(artifacts)
    scope, run_id = _attempt().scope, _attempt().run_id
    data = b'{"schema_version":1}'
    ref = ArtifactRef(run_id=run_id, name=MANIFEST_NAME, version=4, filename=MANIFEST_FILENAME,
                      checksum=sha256_of(data), size_bytes=len(data), media_type="application/json",
                      kind=ArtifactKind.REPORT)
    manifest = RunManifestObject(scope=scope, ref=ref)
    with pytest.raises(ArtifactIntegrityError):
        store.stage_manifest(manifest, b"wrong bytes")
    store.stage_manifest(manifest, data)
    store.stage_manifest(manifest, data)
    assert bucket.created == 1 and store.read_verified(manifest) == data
    assert not artifacts.manifest(run_id) and artifacts.rebuild_index(run_id) == 0
    other_scope = _attempt(owner="user:b").scope
    assert RunManifestObject(scope=other_scope, ref=ref).object_key != manifest.object_key
