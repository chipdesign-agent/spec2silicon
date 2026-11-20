"""Artifact Store：本地文件系统中的版本化存储。

规则（AGENTS.md）：
* 所有 Artifact 带 ``version`` + ``checksum``；
* 失败版本保留，不覆盖历史（红线 6）→ 同名 Artifact 每次写入产生新版本；
* State 里只放 :class:`ArtifactRef`，文件内容留在本层。
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import uuid
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.errors import (
    ArtifactIntegrityError,
    ArtifactNameError,
    ArtifactNotFoundError,
    ConfigurationError,
)
from app.models.artifacts import FILENAME_PATTERN, NAME_PATTERN, RUN_ID_PATTERN, ArtifactRef
from app.models.enums import ArtifactKind, Phase
from app.observability.logging import get_logger

logger = get_logger("storage.artifacts")

META_FILENAME = "meta.json"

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
    """文件系统后端。目录结构：``<root>/<run_id>/<name>/v0001/<filename>``。"""

    def __init__(self, root: Path | str, *, phase: Phase | None = None) -> None:
        self._root = Path(root).expanduser()
        self._phase = phase
        self._lock = threading.Lock()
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
        return ArtifactStore(self._root, phase=phase)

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

        with self._lock:
            version_dir, duplicate_of = self._allocate_version(run_id, name, checksum)
            target = version_dir / filename
            self._atomic_write(target, data)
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
            self._write_meta(version_dir, ref)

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
        candidate = (self._root / ref.relative_path).resolve()
        if not candidate.is_relative_to(self._root):
            raise ArtifactNameError("Artifact 路径越出存储根目录", uri=ref.uri)
        if not candidate.is_file():
            raise ArtifactNotFoundError("Artifact 文件不存在", uri=ref.uri, path=str(candidate))
        return candidate

    def read_bytes(self, ref: ArtifactRef, *, verify: bool = True) -> bytes:
        data = self.path_of(ref).read_bytes()
        if verify:
            actual = sha256_of(data)
            if actual != ref.checksum:
                raise ArtifactIntegrityError(
                    "Artifact checksum 不匹配", uri=ref.uri, expected=ref.checksum, actual=actual
                )
        return data

    def read_text(self, ref: ArtifactRef, *, encoding: str = "utf-8", verify: bool = True) -> str:
        return self.read_bytes(ref, verify=verify).decode(encoding)

    def verify(self, ref: ArtifactRef) -> None:
        self.read_bytes(ref, verify=True)

    # ------------------------------------------------------------------ 查询

    def versions(self, run_id: str, name: str) -> list[ArtifactRef]:
        run_id = self._validate_run_id(run_id)
        name = self._validate_name(name)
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
        run_dir = self._root / run_id
        if not run_dir.is_dir():
            return []
        refs: list[ArtifactRef] = []
        for name_dir in sorted(run_dir.iterdir()):
            if name_dir.is_dir():
                refs.extend(self.versions(run_id, name_dir.name))
        return refs

    def iter_runs(self) -> Iterable[str]:
        if not self._root.is_dir():
            return []
        return sorted(
            child.name
            for child in self._root.iterdir()
            if child.is_dir() and RUN_ID_PATTERN.match(child.name)
        )

    # ------------------------------------------------------------------ 内部

    def _allocate_version(
        self, run_id: str, name: str, checksum: str
    ) -> tuple[Path, int | None]:
        name_dir = self._root / run_id / name
        name_dir.mkdir(parents=True, exist_ok=True)
        existing = sorted(
            (int(child.name[1:]), child)
            for child in name_dir.iterdir()
            if child.is_dir() and child.name[1:].isdigit() and child.name.startswith("v")
        )
        latest_version = existing[-1][0] if existing else 0
        duplicate_of: int | None = None
        if existing:
            latest_meta = existing[-1][1] / META_FILENAME
            if latest_meta.is_file():
                meta = json.loads(latest_meta.read_text("utf-8"))
                if meta.get("checksum") == checksum:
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

    @staticmethod
    def _atomic_write(target: Path, data: bytes) -> None:
        tmp = target.with_name(f".tmp-{uuid.uuid4().hex}")
        tmp.write_bytes(data)
        os.replace(tmp, target)

    @staticmethod
    def _write_meta(version_dir: Path, ref: ArtifactRef) -> None:
        payload = dict(ref.to_manifest())
        payload["written_at"] = datetime.now(UTC).isoformat()
        ArtifactStore._atomic_write(
            version_dir / META_FILENAME,
            json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8"),
        )
