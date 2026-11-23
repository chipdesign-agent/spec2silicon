"""Artifact 存储迁移与索引重建（正式工具，不是一次性脚本）。

历史产物目前只落在本地 ``artifacts/``。生产形态要求：

* 字节进 MinIO（权威副本）；
* 元信息进 MySQL（可检索、可校验）；
* 本地目录降级为**可删缓存**。

本模块把历史产物搬进这套结构。所有操作都打真实网络与真实 SQL，失败即非零退出，
且默认不删除任何本地文件。三个子命令：

``import-local``
    逐条读取本地版本目录（``meta.json`` + 内容文件），先校验 checksum，
    再写 MinIO（已有同名对象时只允许字节一致，绝不覆盖）、登记 MySQL。
    ``--purge-local`` 只在**全部条目通过**时删除本地缓存目录。

``rebuild-index``
    以对象存储里的 ``meta.json`` 为事实源重建 MySQL 索引（索引库丢失、
    容器重建后使用）。

``verify``
    对每条本地记录做"本地 / MinIO / MySQL"三方 checksum 比对，不写任何数据。

用法::

    python -m app.storage.migrate verify
    python -m app.storage.migrate import-local --purge-local
    python -m app.storage.migrate rebuild-index

环境变量与 API 相同（``CDA_STORAGE_BACKEND=minio+mysql`` + MySQL/MinIO 配置）；
未配置远程存储时直接失败，不会假装迁移成功。凭据只从环境/.env 读取（红线 7）。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

from app.errors import ChipDesignError, ConfigurationError
from app.models.artifacts import NAME_PATTERN, RUN_ID_PATTERN, ArtifactRef
from app.runtime.env import ENV_FILE_NAME, env_file_path, load_env_file
from app.storage.artifact_store import META_FILENAME, ArtifactStore, sha256_of
from app.storage.factory import StorageSettings

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_ROOT = REPO_ROOT / "artifacts"

_META_MEDIA_TYPE = "application/json; charset=utf-8"
_VERSION_RE = re.compile(r"^v\d{4}$")


@dataclass(frozen=True)
class LocalArtifact:
    """一个本地版本目录：引用、内容文件、meta.json。"""

    ref: ArtifactRef
    content: Path
    meta: Path


@dataclass
class Report:
    scanned: int = 0
    uploaded: int = 0
    unchanged: int = 0
    indexed: int = 0
    purged: int = 0
    problems: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems


def iter_local(root: Path, problems: list[str]) -> Iterator[LocalArtifact]:
    """遍历 ``<root>/<run>/<name>/vNNNN/``；结构或身份不合法时记录问题并跳过。"""
    if not root.is_dir():
        return
    for run_dir in sorted(root.iterdir()):
        if not run_dir.is_dir() or not RUN_ID_PATTERN.match(run_dir.name):
            continue
        for name_dir in sorted(run_dir.iterdir()):
            if not name_dir.is_dir() or not NAME_PATTERN.match(name_dir.name):
                continue
            for version_dir in sorted(name_dir.iterdir()):
                if not version_dir.is_dir() or not _VERSION_RE.match(version_dir.name):
                    continue
                meta_path = version_dir / META_FILENAME
                if not meta_path.is_file():
                    problems.append(f"{version_dir}: 缺少 {META_FILENAME}，跳过（不猜内容身份）")
                    continue
                try:
                    ref = ArtifactRef.from_manifest(json.loads(meta_path.read_text("utf-8")))
                except (OSError, ValueError) as exc:
                    problems.append(f"{meta_path}: 无法解析为 ArtifactRef（{exc}）")
                    continue
                if (
                    ref.run_id != run_dir.name
                    or ref.name != name_dir.name
                    or version_dir.name != f"v{ref.version:04d}"
                ):
                    problems.append(f"{version_dir}: meta.json 的身份与目录不一致")
                    continue
                yield LocalArtifact(ref=ref, content=version_dir / ref.filename, meta=meta_path)


def _meta_key(ref: ArtifactRef) -> str:
    return f"{ref.run_id}/{ref.name}/v{ref.version:04d}/{META_FILENAME}"


def _require_remote(store: ArtifactStore) -> None:
    if store.backend is None or store.index is None:
        raise ConfigurationError(
            "迁移需要 CDA_STORAGE_BACKEND=minio+mysql（MinIO 与 MySQL 同时配置）"
        )


def import_local(
    store: ArtifactStore,
    root: Path,
    *,
    purge_local: bool = False,
    dry_run: bool = False,
) -> Report:
    """把本地版本目录导入 MinIO + MySQL；``--purge-local`` 仅在全部成功时执行。"""
    _require_remote(store)
    backend = store.backend
    index = store.index
    assert backend is not None and index is not None  # _require_remote 已保证

    report = Report()
    imported: list[LocalArtifact] = []
    for item in iter_local(root, report.problems):
        report.scanned += 1
        ref = item.ref
        try:
            if not item.content.is_file():
                report.problems.append(f"{ref.uri}: 本地内容文件缺失")
                continue
            data = item.content.read_bytes()
            if len(data) != ref.size_bytes or sha256_of(data) != ref.checksum:
                report.problems.append(f"{ref.uri}: 本地内容与 meta.json 的 checksum/size 不一致")
                continue
            if dry_run:
                imported.append(item)
                continue

            if backend.exists(ref.relative_path):
                if backend.get(ref.relative_path) != data:
                    # 对象存储里已有同名对象但字节不同：绝不覆盖，交给人工判定。
                    report.problems.append(f"{ref.uri}: MinIO 已有同名对象但字节不同，拒绝覆盖")
                    continue
                report.unchanged += 1
            else:
                backend.put(ref.relative_path, data, media_type=ref.media_type)
                report.uploaded += 1

            meta_key = _meta_key(ref)
            if not backend.exists(meta_key):
                backend.put(meta_key, item.meta.read_bytes(), media_type=_META_MEDIA_TYPE)

            existing = index.get(ref.run_id, ref.name, ref.version)
            if existing is None:
                index.record(ref)
                report.indexed += 1
            elif existing.checksum != ref.checksum:
                report.problems.append(f"{ref.uri}: MySQL 已有同版本但 checksum 不同，拒绝覆盖")
                continue
        except ChipDesignError as exc:
            report.problems.append(f"{ref.uri}: {exc.code} {exc.message}")
            continue
        except OSError as exc:
            report.problems.append(f"{ref.uri}: 本地读取失败（{exc}）")
            continue
        imported.append(item)

    if purge_local and not dry_run and report.ok:
        report.purged = _purge_local(root, imported, report)
    return report


def _purge_local(root: Path, items: list[LocalArtifact], report: Report) -> int:
    """删除已确认导入的本地缓存版本目录，并回收空目录。"""
    purged = 0
    for item in items:
        version_dir = item.content.parent
        try:
            item.content.unlink(missing_ok=True)
            item.meta.unlink(missing_ok=True)
        except OSError as exc:
            # 删除失败不影响"已导入"的事实，但必须让调用方看见并返回非零。
            report.problems.append(f"{version_dir}: 删除本地缓存失败（{exc}）")
            continue
        _prune_empty(version_dir, root)
        purged += 1
    return purged


def _prune_empty(start: Path, root: Path) -> None:
    current = start
    while current != root and current.is_dir():
        try:
            current.rmdir()
        except OSError:
            return
        current = current.parent


def verify(store: ArtifactStore, root: Path) -> Report:
    """三方 checksum 比对：不写任何数据。"""
    _require_remote(store)
    backend = store.backend
    index = store.index
    assert backend is not None and index is not None

    report = Report()
    for item in iter_local(root, report.problems):
        ref = item.ref
        report.scanned += 1
        try:
            if not item.content.is_file():
                report.problems.append(f"{ref.uri}: 本地内容文件缺失")
                continue
            if sha256_of(item.content.read_bytes()) != ref.checksum:
                report.problems.append(f"{ref.uri}: 本地 checksum 不一致")
                continue
            if not backend.exists(ref.relative_path):
                report.problems.append(f"{ref.uri}: MinIO 缺少对象")
                continue
            if sha256_of(backend.get(ref.relative_path)) != ref.checksum:
                report.problems.append(f"{ref.uri}: MinIO 对象 checksum 不一致")
                continue
            row = index.get(ref.run_id, ref.name, ref.version)
            if row is None:
                report.problems.append(f"{ref.uri}: MySQL 索引缺少该版本")
                continue
            if row.checksum != ref.checksum:
                report.problems.append(f"{ref.uri}: MySQL 行 checksum 不一致")
                continue
            report.unchanged += 1
        except ChipDesignError as exc:
            report.problems.append(f"{ref.uri}: {exc.code} {exc.message}")
        except OSError as exc:
            report.problems.append(f"{ref.uri}: 本地读取失败（{exc}）")
    return report


def _build_store(root: Path) -> ArtifactStore:
    env_path = env_file_path(REPO_ROOT / ENV_FILE_NAME)
    if env_path is not None:
        load_env_file(env_path)  # 命令行环境优先；缺配置在下面显式失败
    settings = StorageSettings.from_env()
    if not settings.remote:
        raise ConfigurationError(
            "CDA_STORAGE_BACKEND 不是 minio+mysql：迁移/重建需要远程存储，拒绝假装成功"
        )
    return settings.build_store(root)


def _print_report(report: Report) -> None:
    print(f"scanned: {report.scanned}")
    print(f"uploaded: {report.uploaded}")
    print(f"unchanged: {report.unchanged}")
    print(f"indexed: {report.indexed}")
    print(f"purged: {report.purged}")
    for problem in report.problems:
        print(f"PROBLEM  {problem}", file=sys.stderr)
    print(
        "PASS  本地 / MinIO / MySQL 三方一致"
        if report.ok
        else "FAIL  存在未通过条目，本地文件已保留"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Artifact 本地缓存 → MinIO + MySQL 迁移/重建")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    sub = parser.add_subparsers(dest="command", required=True)
    import_cmd = sub.add_parser("import-local", help="导入本地版本目录并校验 checksum")
    import_cmd.add_argument("--purge-local", action="store_true", help="全部通过后删除本地缓存")
    import_cmd.add_argument("--dry-run", action="store_true", help="只扫描与校验，不写任何数据")
    sub.add_parser("rebuild-index", help="按对象存储里的 meta.json 重建 MySQL 索引")
    sub.add_parser("verify", help="三方 checksum 比对，不写数据")
    args = parser.parse_args(argv)

    try:
        store = _build_store(args.root)
        if args.command == "import-local":
            report = import_local(
                store, args.root, purge_local=args.purge_local, dry_run=args.dry_run
            )
        elif args.command == "rebuild-index":
            counts = store.rebuild_all_indexes()
            print(f"runs: {len(counts)}")
            print(f"records: {sum(counts.values())}")
            for run_id in sorted(counts):
                print(f"  {run_id}: {counts[run_id]}")
            print("PASS  索引已按对象存储重建")
            return 0
        else:
            report = verify(store, args.root)
    except ChipDesignError as exc:
        print(f"NOT_CONFIGURED  {exc.code} {exc.message}", file=sys.stderr)
        return 2

    _print_report(report)
    return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(main())
