"""Artifact Store：本地版本化存储 + 可选远程镜像。

规则（AGENTS.md）：
* 所有 Artifact 带 ``version`` + ``checksum``；
* 失败版本保留，不覆盖历史（红线 6）→ 同名 Artifact 每次写入产生新版本；
* State 里只放 :class:`ArtifactRef`，文件内容留在本层。

存储分层（用户要求）：元信息进 MySQL，文件字节进 MinIO。
本地目录是**可删缓存**，不是权威：``path_of()`` 每次命中本地文件都先按
``ArtifactRef.checksum`` 复核，损坏/被改动即回源 MinIO 重写缓存；本地缺失同样回源。
写入时三方同时落地，MySQL 索引是元信息的权威视图（可由对象存储里的
``meta.json`` 无损重建）。
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from app.errors import (
    ArtifactIntegrityError,
    ArtifactNameError,
    ArtifactNotFoundError,
    ConfigurationError,
)
from app.models.artifacts import FILENAME_PATTERN, NAME_PATTERN, RUN_ID_PATTERN, ArtifactRef
from app.models.enums import ArtifactKind, Phase
from app.observability.logging import get_logger

if TYPE_CHECKING:
    from app.persistence.artifact_index import MySQLArtifactIndex
    from app.storage.backend import ArtifactRemoteBackend

logger = get_logger("storage.artifacts")

META_FILENAME = "meta.json"
#: ``meta.json`` 在对象存储里的 content-type；与本地写入的字节完全一致。
_META_MEDIA_TYPE = "application/json; charset=utf-8"

_DEFAULT_MEDIA_TYPES = {
    ".v": "text/x-verilog",
    ".sv": "text/x-systemverilog",
    ".py": "text/x-python",
    ".xml": "application/xml",
    ".json": "application/json",
    ".md": "text/markdown",
    ".log": "text/plain",
    ".txt": "text/plain",
    ".yaml": "application/yaml",
    ".yml": "application/yaml",
    ".dat": "application/octet-stream",
    ".vcd": "application/x-vcd",
    ".fst": "application/octet-stream",
    ".def": "text/plain",
    ".gds": "application/octet-stream",
    ".svg": "image/svg+xml",
    ".rpt": "text/plain",
}


def sha256_of(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def guess_media_type(filename: str) -> str:
    return _DEFAULT_MEDIA_TYPES.get(Path(filename).suffix.lower(), "application/octet-stream")


class ArtifactStore:
    """文件系统后端。目录结构：``<root>/<run_id>/<name>/v0001/<filename>``。

    ``backend`` / ``index`` 都为空时行为与历史版本完全一致（纯本地）。
    """

    def __init__(
        self,
        root: Path | str,
        *,
        phase: Phase | None = None,
        backend: ArtifactRemoteBackend | None = None,
        index: MySQLArtifactIndex | None = None,
    ) -> None:
        self._root = Path(root).expanduser()
        self._phase = phase
        self._backend = backend
        self._index = index
        # 写锁按 (run_id, name) 分桶：不同 Artifact 并发写不再互相阻塞。
        # 每个写入含一次 MinIO put 与一次 MySQL insert，全局锁会把整个 run 串行化。
        # 字典随 (run, name) 数量增长，与历史 run 数同量级，可接受。
        self._locks: dict[tuple[str, str], threading.Lock] = {}
        self._locks_guard = threading.Lock()
        try:
            self._root.mkdir(parents=True, exist_ok=True)
        except OSError as exc:  # pragma: no cover - 依赖文件系统状态
            raise ConfigurationError(
                "无法创建 Artifact 根目录", root=str(self._root), error=str(exc)
            ) from exc
        self._root = self._root.resolve()

    # ------------------------------------------------------------------ 基础属性

    @property
    def root(self) -> Path:
        return self._root

    @property
    def phase(self) -> Phase | None:
        return self._phase

    def with_phase(self, phase: Phase) -> ArtifactStore:
        return ArtifactStore(
            self._root, phase=phase, backend=self._backend, index=self._index
        )

    @property
    def backend(self) -> ArtifactRemoteBackend | None:
        return self._backend

    @property
    def index(self) -> MySQLArtifactIndex | None:
        return self._index

    def storage_summary(self) -> dict[str, Any]:
        """不含凭据的存储构成摘要，供 ``/health`` 使用。

        ``byte_authority`` / ``meta_authority`` 明确回答"谁是权威"：远程模式下
        字节权威是 MinIO、元信息权威是 MySQL，本地目录只是 ``cache``。
        """
        remote = self._backend is not None
        return {
            "local_root": str(self._root),
            "backend": "local" if self._backend is None else self._backend.name,
            "index": "meta.json" if self._index is None else self._index.name,
            "byte_authority": "minio" if remote else "local",
            "meta_authority": "mysql" if self._index is not None else "meta.json",
            "local_role": "cache" if remote else "authority",
        }

    # ------------------------------------------------------------------ 校验

    @staticmethod
    def _validate_run_id(run_id: str) -> str:
        if not RUN_ID_PATTERN.match(run_id or ""):
            raise ArtifactNameError("run_id 非法", run_id=run_id)
        return run_id

    @staticmethod
    def _validate_name(name: str) -> str:
        if not NAME_PATTERN.match(name or ""):
            raise ArtifactNameError("Artifact name 非法（禁止路径分隔符与 ..）", name=name)
        return name

    @staticmethod
    def _validate_filename(filename: str) -> str:
        if not FILENAME_PATTERN.match(filename or ""):
            raise ArtifactNameError("Artifact filename 非法", filename=filename)
        return filename

    # ------------------------------------------------------------------ 写入

    @contextmanager
    def _artifact_lock(self, run_id: str, name: str) -> Iterator[None]:
        """按 ``(run_id, name)`` 分桶的写锁。

        同一 Artifact 名仍然串行（版本号分配与"本地 / MinIO / 索引"三写的
        顺序依赖它）；不同 Artifact 之间不再互相阻塞。跨进程的互斥由
        :meth:`_allocate_version` 的 ``mkdir`` 原子竞争负责，不靠这把锁。
        """
        key = (run_id, name)
        with self._locks_guard:
            lock = self._locks.get(key)
            if lock is None:
                lock = threading.Lock()
                self._locks[key] = lock
        with lock:
            yield

    def put_bytes(
        self,
        *,
        run_id: str,
        name: str,
        data: bytes,
        kind: ArtifactKind,
        media_type: str | None = None,
        filename: str | None = None,
    ) -> ArtifactRef:
        run_id = self._validate_run_id(run_id)
        name = self._validate_name(name)
        filename = self._validate_filename(filename or name)
        checksum = sha256_of(data)

        with self._artifact_lock(run_id, name):
            version_dir, duplicate_of = self._allocate_version(run_id, name, checksum)
            ref = ArtifactRef(
                run_id=run_id,
                name=name,
                version=int(version_dir.name[1:]),
                filename=filename,
                checksum=checksum,
                size_bytes=len(data),
                media_type=media_type or guess_media_type(filename),
                kind=kind,
                phase=self._phase,
                duplicate_of=duplicate_of,
            )
            # 本地缓存被清空 / 换机器后版本号会从 v0001 重来：写任何字节之前先问索引，
            # 同内容放行（缓存重建），异内容拒绝（不覆盖历史）。
            self._guard_indexed_version(ref)
            meta_bytes = self._meta_bytes(ref)
            self._atomic_write(version_dir / filename, data)
            self._write_meta(version_dir, meta_bytes)
            # 远程副本在锁内写：保证"版本号、本地文件、对象 key、元信息"四者同源。
            # 失败即抛 StorageBackendError——本地文件保留，但本次 put 不算成功。
            if self._backend is not None:
                self._backend.put(ref.relative_path, data, media_type=ref.media_type)
                # meta 与内容一起进对象存储：索引才能从 MinIO 完整重建（rebuild_index）。
                self._backend.put(
                    self._meta_key(ref), meta_bytes, media_type=_META_MEDIA_TYPE
                )
            if self._index is not None:
                self._index.record(ref)  # 幂等：同版本同内容视为已登记

        logger.debug(
            "artifact written",
            extra={"uri": ref.uri, "bytes": ref.size_bytes, "kind": kind.value},
        )
        return ref

    def put_text(
        self,
        *,
        run_id: str,
        name: str,
        text: str,
        kind: ArtifactKind,
        media_type: str | None = None,
        filename: str | None = None,
        encoding: str = "utf-8",
    ) -> ArtifactRef:
        return self.put_bytes(
            run_id=run_id,
            name=name,
            data=text.encode(encoding),
            kind=kind,
            media_type=media_type or "text/plain; charset=utf-8",
            filename=filename or f"{name}.txt",
        )

    def put_json(
        self,
        *,
        run_id: str,
        name: str,
        payload: Any,
        kind: ArtifactKind = ArtifactKind.REPORT,
        filename: str | None = None,
    ) -> ArtifactRef:
        text = json.dumps(payload, ensure_ascii=False, indent=2, default=str)
        return self.put_bytes(
            run_id=run_id,
            name=name,
            data=text.encode("utf-8"),
            kind=kind,
            media_type="application/json; charset=utf-8",
            filename=filename or f"{name}.json",
        )

    def put_file(
        self,
        *,
        run_id: str,
        name: str,
        source: Path | str,
        kind: ArtifactKind,
        media_type: str | None = None,
        filename: str | None = None,
    ) -> ArtifactRef:
        path = Path(source)
        if not path.is_file():
            raise ArtifactNotFoundError("源文件不存在", source=str(path))
        return self.put_bytes(
            run_id=run_id,
            name=name,
            data=path.read_bytes(),
            kind=kind,
            media_type=media_type,
            filename=filename or path.name,
        )

    # ------------------------------------------------------------------ 读取

    def path_of(self, ref: ArtifactRef) -> Path:
        """返回本地路径；本地副本不可信时回源对象存储重新物化。

        远程模式下本地目录只是缓存：文件被改动、截断或校验失败时不会直接返回，
        而是删掉缓存、从 MinIO 取回并按 ``checksum`` 复核后再写回。纯本地模式
        没有回源能力，缓存损坏同样显式报完整性错误，不返回脏文件。
        """
        candidate = (self._root / ref.relative_path).resolve()
        if not candidate.is_relative_to(self._root):
            raise ArtifactNameError("Artifact 路径越出存储根目录", uri=ref.uri)
        if candidate.is_file():
            if self._local_matches(candidate, ref):
                return candidate
            # 回源之前先删缓存：回源失败时不能让损坏副本继续被后续读取命中。
            candidate.unlink(missing_ok=True)
            logger.warning(
                "local artifact cache failed verification; refetching",
                extra={"uri": ref.uri},
            )
            if self._backend is None:
                raise ArtifactIntegrityError(
                    "本地缓存 checksum 不匹配，且未配置对象存储可回源",
                    uri=ref.uri,
                    expected=ref.checksum,
                )
        elif self._backend is None:
            raise ArtifactNotFoundError("Artifact 文件不存在", uri=ref.uri, path=str(candidate))

        data = self._backend.get(ref.relative_path)
        actual = sha256_of(data)
        if actual != ref.checksum:
            raise ArtifactIntegrityError(
                "从对象存储物化时 checksum 不匹配",
                uri=ref.uri,
                expected=ref.checksum,
                actual=actual,
            )
        candidate.parent.mkdir(parents=True, exist_ok=True)
        self._atomic_write(candidate, data)
        logger.info(
            "artifact materialized from remote backend",
            extra={"uri": ref.uri, "bytes": len(data)},
        )
        return candidate

    def read_bytes(self, ref: ArtifactRef, *, verify: bool = True) -> bytes:
        # ``path_of`` 已保证缓存可信；这里再校验一次，堵住“取路径后文件被改”的窗口。
        data = self.path_of(ref).read_bytes()
        if verify:
            actual = sha256_of(data)
            if actual != ref.checksum:
                raise ArtifactIntegrityError(
                    "Artifact checksum 不匹配", uri=ref.uri, expected=ref.checksum, actual=actual
                )
        return data

    def authoritative_view(self) -> ArtifactStore | _AuthoritativeArtifactStore:
        """返回只从权威副本读取的门面；纯本地模式直接返回自身。

        导出、Canvas 等链路需要把同一个门面继续传给下游校验函数，避免其中某一步
        重新命中本地缓存。写操作与元信息查询仍委托给原 store。
        """

        if self._backend is None:
            return self
        return _AuthoritativeArtifactStore(self)

    def read_authoritative_bytes(self, ref: ArtifactRef) -> bytes:
        """直接读取权威副本；远程模式绝不把本地缓存当作 MinIO 已可用的证据。

        读取成功后可按需刷新本地缓存，但返回字节始终来自对象存储。MinIO 不可用时
        由 backend 原样抛 ``StorageBackendError``（HTTP 503），不回退本地文件。
        """

        if self._backend is None:
            return self.read_bytes(ref)
        data = self._backend.get(ref.relative_path)
        actual = sha256_of(data)
        if actual != ref.checksum:
            raise ArtifactIntegrityError(
                "权威 Artifact checksum 不匹配", uri=ref.uri, expected=ref.checksum, actual=actual
            )
        candidate = (self._root / ref.relative_path).resolve()
        if not candidate.is_relative_to(self._root):
            raise ArtifactNameError("Artifact 路径越出存储根目录", uri=ref.uri)
        # 权威读取仍每次回源；已验证的本地副本无需替换，避免 Windows 下并发读阻断缓存写。
        with self._artifact_lock(ref.run_id, ref.name):
            if not self._local_matches(candidate, ref):
                candidate.parent.mkdir(parents=True, exist_ok=True)
                self._atomic_write(candidate, data)
        return data

    def read_text(self, ref: ArtifactRef, *, encoding: str = "utf-8", verify: bool = True) -> str:
        return self.read_bytes(ref, verify=verify).decode(encoding)

    def verify(self, ref: ArtifactRef) -> None:
        self.read_bytes(ref, verify=True)

    # ------------------------------------------------------------------ 查询

    def versions(self, run_id: str, name: str) -> list[ArtifactRef]:
        run_id = self._validate_run_id(run_id)
        name = self._validate_name(name)
        if self._index is not None:
            # 索引是权威：本地目录被清掉也仍然查得到历史。
            return self._index.versions(run_id, name)
        name_dir = self._root / run_id / name
        if not name_dir.is_dir():
            return []
        refs: list[ArtifactRef] = []
        for child in sorted(name_dir.iterdir()):
            if not child.is_dir() or not child.name.startswith("v"):
                continue
            meta_path = child / META_FILENAME
            if not meta_path.is_file():
                continue
            refs.append(ArtifactRef.from_manifest(json.loads(meta_path.read_text("utf-8"))))
        return sorted(refs, key=lambda ref: ref.version)

    def latest(self, run_id: str, name: str) -> ArtifactRef | None:
        refs = self.versions(run_id, name)
        return refs[-1] if refs else None

    def manifest(self, run_id: str) -> list[ArtifactRef]:
        """某个 run 下所有 Artifact 引用（按名称、版本排序）。"""
        run_id = self._validate_run_id(run_id)
        if self._index is not None:
            return self._index.list_run(run_id)
        run_dir = self._root / run_id
        if not run_dir.is_dir():
            return []
        refs: list[ArtifactRef] = []
        for name_dir in sorted(run_dir.iterdir()):
            if name_dir.is_dir():
                refs.extend(self.versions(run_id, name_dir.name))
        return refs

    def iter_runs(self) -> list[str]:
        """全部 run id：本地缓存与 MySQL 索引的并集（索引可用时以它为准）。

        本地目录可删：只扫本地会让“清掉缓存后 run 消失”。索引是元信息权威，
        两者取并集既保留尚未登记的历史本地目录，也不会漏掉缓存已删的 run。
        """
        local: set[str] = set()
        if self._root.is_dir():
            local = {
                child.name
                for child in self._root.iterdir()
                if child.is_dir() and RUN_ID_PATTERN.match(child.name)
            }
        if self._index is None:
            return sorted(local)
        lookup = getattr(self._index, "list_runs", None)
        if lookup is None:  # 极简索引实现可以不做枚举，本地结果仍然可用
            return sorted(local)
        return sorted(local | {str(run_id) for run_id in lookup()})

    # ------------------------------------------------------------------ 维护

    def rebuild_index(self, run_id: str) -> int:
        """从对象存储里的 ``meta.json`` 重建该 run 的元信息索引，返回登记条数。

        只在远程模式可用（必须同时有 backend 与 index）。幂等：已登记的版本
        由 :meth:`MySQLArtifactIndex.record` 接受。

        存在的理由：索引是物化视图，MinIO 才是权威副本。索引丢失后
        ``versions()`` / ``manifest()`` 会返回空，交付物在界面上就"消失"了；
        而字节仍在对象存储里，应当能无损恢复。
        """
        run_id = self._validate_run_id(run_id)
        if self._backend is None or self._index is None:
            raise ConfigurationError(
                "重建索引需要同时配置对象存储后端与 MySQL 索引", run_id=run_id
            )
        list_prefix = getattr(self._backend, "list_prefix", None)
        if list_prefix is None:
            raise ConfigurationError(
                "当前后端不支持列举，无法重建索引", backend=self._backend.name
            )
        count = 0
        for key, _size in list_prefix(f"{run_id}/"):
            if not key.endswith("/" + META_FILENAME):
                continue
            payload = json.loads(self._backend.get(key).decode("utf-8"))
            ref = ArtifactRef.from_manifest(payload)
            if ref.run_id != run_id:
                raise ArtifactIntegrityError(
                    "meta.json 与列举前缀不一致", uri=ref.uri, prefix=run_id
                )
            self._index.record(ref)
            count += 1
        logger.info("artifact index rebuilt", extra={"run_id": run_id, "count": count})
        return count

    def rebuild_all_indexes(self) -> dict[str, int]:
        """按对象存储里的 ``meta.json`` 重建**所有** run 的索引。

        用途：迁移后补齐索引、索引库丢失后的整体恢复。返回 ``{run_id: 条数}``。
        与 :meth:`rebuild_index` 一样要求对象存储支持列举，且只登记、不删除。
        """
        if self._backend is None or self._index is None:
            raise ConfigurationError("重建索引需要同时配置对象存储后端与 MySQL 索引")
        list_prefix = getattr(self._backend, "list_prefix", None)
        if list_prefix is None:
            raise ConfigurationError(
                "当前后端不支持列举，无法重建索引", backend=self._backend.name
            )
        counts: dict[str, int] = {}
        for key, _size in list_prefix(""):
            if not key.endswith("/" + META_FILENAME):
                continue
            payload = json.loads(self._backend.get(key).decode("utf-8"))
            ref = ArtifactRef.from_manifest(payload)
            self._index.record(ref)
            counts[ref.run_id] = counts.get(ref.run_id, 0) + 1
        logger.info(
            "artifact indexes rebuilt",
            extra={"runs": len(counts), "records": sum(counts.values())},
        )
        return counts

    # ------------------------------------------------------------------ 内部

    @staticmethod
    def _local_matches(path: Path, ref: ArtifactRef) -> bool:
        """本地缓存是否与引用同源：先比大小，再算 SHA-256。"""
        try:
            if path.stat().st_size != ref.size_bytes:
                return False
            return sha256_of(path.read_bytes()) == ref.checksum
        except OSError:
            return False

    def _allocate_version(
        self, run_id: str, name: str, checksum: str
    ) -> tuple[Path, int | None]:
        """分配版本号并创建版本目录（``mkdir`` 是跨进程的仲裁者）。

        起点取"本地已有序号"与"索引已有序号"中的较大者：本地目录是可删缓存，
        清空后只扫本地会从 v0001 重来，于是新内容撞上索引里的历史行、被
        :meth:`_guard_indexed_version` 拒绝。索引可用时以它为准，扫本地只是
        为了避免索引落后时的无谓重试。
        """
        name_dir = self._root / run_id / name
        name_dir.mkdir(parents=True, exist_ok=True)
        existing = sorted(
            (int(child.name[1:]), child)
            for child in name_dir.iterdir()
            if child.is_dir() and child.name[1:].isdigit() and child.name.startswith("v")
        )
        latest_version = existing[-1][0] if existing else 0
        latest_checksum: str | None = None
        if existing:
            latest_meta = existing[-1][1] / META_FILENAME
            if latest_meta.is_file():
                meta = json.loads(latest_meta.read_text("utf-8"))
                latest_checksum = meta.get("checksum")

        lookup_latest = getattr(self._index, "latest", None)
        if lookup_latest is not None:
            indexed = lookup_latest(run_id, name)
            # ``>=``：同序号时索引更可信（本地 meta 可能缺失，或本地是旧缓存）。
            if indexed is not None and indexed.version >= latest_version:
                latest_version = indexed.version
                latest_checksum = indexed.checksum

        duplicate_of: int | None = None
        if latest_version and latest_checksum == checksum:
            duplicate_of = latest_version

        next_version = latest_version + 1
        for _ in range(8):
            candidate = name_dir / f"v{next_version:04d}"
            try:
                candidate.mkdir()
                return candidate, duplicate_of
            except FileExistsError:
                next_version += 1
        raise ConfigurationError("Artifact 版本目录分配失败", run_id=run_id, name=name)

    def _guard_indexed_version(self, ref: ArtifactRef) -> None:
        """索引里已有同一版本时，只允许同内容重放。

        触发场景是版本号"重来"：本地缓存被清空、换机器、或从对象存储重建。
        同内容放行让重建变得幂等；异内容必须报错，否则就是静默覆盖历史。
        """
        if self._index is None:
            return
        lookup = getattr(self._index, "get", None)
        if lookup is None:  # 极简索引实现可以不做预检，但不能因此报错
            return
        existing = lookup(ref.run_id, ref.name, ref.version)
        if existing is None:
            return
        if existing.checksum != ref.checksum:
            raise ArtifactIntegrityError(
                "索引里已有同一版本但内容不同，拒绝覆盖历史",
                uri=ref.uri,
                expected=existing.checksum,
                actual=ref.checksum,
            )

    @staticmethod
    def _atomic_write(target: Path, data: bytes) -> None:
        tmp = target.with_name(f".tmp-{uuid.uuid4().hex}")
        tmp.write_bytes(data)
        os.replace(tmp, target)

    @staticmethod
    def _meta_bytes(ref: ArtifactRef) -> bytes:
        """内容与本地 ``meta.json`` 完全一致的字节（含 ``written_at``）。"""
        payload = dict(ref.to_manifest())
        payload["written_at"] = datetime.now(UTC).isoformat()
        return json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")

    @staticmethod
    def _meta_key(ref: ArtifactRef) -> str:
        return f"{ref.run_id}/{ref.name}/v{ref.version:04d}/{META_FILENAME}"

    @staticmethod
    def _write_meta(version_dir: Path, payload: bytes) -> None:
        ArtifactStore._atomic_write(version_dir / META_FILENAME, payload)


class _AuthoritativeArtifactStore:
    """远程 store 的权威读取门面；其余操作通过 ``__getattr__`` 原样委托。"""

    def __init__(self, store: ArtifactStore) -> None:
        self._store = store

    def __getattr__(self, name: str) -> Any:
        return getattr(self._store, name)

    def read_bytes(self, ref: ArtifactRef, *, verify: bool = True) -> bytes:
        del verify  # 权威读取始终校验 checksum
        return self._store.read_authoritative_bytes(ref)

    def read_text(
        self, ref: ArtifactRef, *, encoding: str = "utf-8", verify: bool = True
    ) -> str:
        return self.read_bytes(ref, verify=verify).decode(encoding)

    def path_of(self, ref: ArtifactRef) -> Path:
        self._store.read_authoritative_bytes(ref)
        return self._store.path_of(ref)

    def verify(self, ref: ArtifactRef) -> None:
        self.read_bytes(ref, verify=True)
