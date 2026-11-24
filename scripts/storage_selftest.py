"""存储分层验收（真实容器，不是 mock）。

前提：``make storage-env && make storage-up && make db-init PROFILE=test``。
脚本强制使用 ``CDA_MYSQL_PROFILE=test``，数据库名与 MinIO 桶名必须含 ``test``，
绝不会连接或改写 main profile。

它做什么（每一步都打真实网络/真实 SQL，失败即非零退出）：

1. 按 ``docker/.env.storage`` 装配 ``ArtifactStore``（fail-closed：连不上直接失败）；
2. 写一个 Artifact → 断言 MinIO 里有同名对象、MySQL 里有同版本行，checksum 三处一致；
3. 再写一个内容不同的版本 → 断言版本号递增且历史行没被覆盖（红线 6）；
4. 删掉本地缓存文件 → 读回时从 MinIO 物化，内容与大小必须还原；
5. 篡改 MinIO 里的对象 → 读回必须报 ``ArtifactIntegrityError``（红线：checksum 校验），
   随后把原始字节写回去，不留脏数据；
6. 打印一行摘要供 PROGRESS/ACCEPTANCE 引用。

用法：
    python scripts/storage_selftest.py
    python scripts/storage_selftest.py --root out/storage-selftest --keep
"""

from __future__ import annotations

import argparse
import sys
from datetime import UTC, datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.errors import (  # noqa: E402
    ArtifactIntegrityError,
    ConfigurationError,
    StorageBackendError,
)
from app.models.enums import ArtifactKind  # noqa: E402
from app.persistence.db_profiles import (  # noqa: E402
    DatabaseProfile,
    require_disposable_name,
    require_same_mysql_target,
)
from app.persistence.platform_db import PlatformDatabase, PlatformSettings  # noqa: E402
from app.runtime.env import load_env_file  # noqa: E402
from app.storage.factory import StorageSettings  # noqa: E402

DEFAULT_ENV_FILE = REPO_ROOT / "docker" / ".env.storage"
DEFAULT_ROOT = REPO_ROOT / "out" / "storage-selftest"


class CheckFailed(RuntimeError):
    """验收断言失败（与"配置缺失/连不上"区分开）。"""


def _check(condition: bool, message: str) -> None:
    if not condition:
        raise CheckFailed(message)


def _run_id(now: datetime) -> str:
    return "storage-selftest-" + now.strftime("%Y%m%dT%H%M%SZ")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="MySQL + MinIO 存储分层真实验收")
    parser.add_argument("--env-file", type=Path, default=DEFAULT_ENV_FILE)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    args = parser.parse_args(argv)

    if not args.env_file.is_file():
        print(f"缺少 {args.env_file}：先跑 make storage-env", file=sys.stderr)
        return 2
    env: dict[str, str] = {}
    load_env_file(args.env_file, env=env, override=True)
    env["CDA_MYSQL_PROFILE"] = "test"
    env["CDA_STORAGE_BACKEND"] = "minio+mysql"

    now = datetime.now(UTC)
    run_id = _run_id(now)
    root = args.root.expanduser()
    root.mkdir(parents=True, exist_ok=True)

    try:
        settings = StorageSettings.from_env(env)
        if not settings.remote or settings.mysql is None or settings.minio is None:
            raise ConfigurationError("test profile 未配置 minio+mysql")
        if settings.mysql.profile is not DatabaseProfile.TEST:
            raise ConfigurationError("MySQL profile 不是 test，拒绝验收")
        if settings.minio.profile is not DatabaseProfile.TEST:
            raise ConfigurationError("MinIO profile 不是 test，拒绝验收")
        platform_settings = PlatformSettings.from_env(env, profile="test")
        if platform_settings is None:
            raise ConfigurationError("缺少 CDA_MYSQL_TEST_* 平台库配置")
        require_same_mysql_target(platform_settings, settings.mysql, mode="存储验收")
        require_disposable_name(settings.mysql.database, profile="test", kind="数据库")
        require_disposable_name(settings.minio.bucket, profile="test", kind="MinIO 桶")
        store = settings.build_store(root)
        PlatformDatabase(platform_settings).ensure_schema()
        if store.backend is None:
            raise ConfigurationError("test profile 未装配 MinIO 后端")
        store.backend.require_bucket()
    except ConfigurationError as exc:
        print(f"存储配置无效：{exc.code} {exc.message}", file=sys.stderr)
        return 2
    except StorageBackendError as exc:
        print(f"存储基础设施不可用：{exc.code} {exc.message}", file=sys.stderr)
        return 69

    backend = store.backend
    index = store.index
    assert backend is not None and index is not None  # 远程模式下必然装配

    try:
        # ---- 1. 首次写入：本地 + MinIO + MySQL 三处同源 -----------------------
        first = b"// storage selftest v1\nmodule selftest; endmodule\n"
        ref1 = store.put_bytes(
            run_id=run_id,
            name="selftest_rtl",
            data=first,
            kind=ArtifactKind.RTL,
            media_type="text/x-systemverilog",
            filename="selftest.sv",
        )
        _check(ref1.version == 1, f"首个版本应为 1，实际 {ref1.version}")
        _check(backend.exists(ref1.relative_path), "MinIO 里缺少刚写入的对象")
        _check(
            backend.get(ref1.relative_path) == first,
            "MinIO 里对象字节与写入内容不一致",
        )
        rows = index.versions(run_id, "selftest_rtl")
        _check(len(rows) == 1, f"MySQL 应有 1 行，实际 {len(rows)}")
        _check(
            rows[0].checksum == ref1.checksum and rows[0].size_bytes == ref1.size_bytes,
            "MySQL 行与 ArtifactRef 的 checksum/size 不一致",
        )
        _check(
            rows[0].relative_path == ref1.relative_path,
            "MySQL 的 object_key 与本地相对路径不一致",
        )

        # ---- 2. 再写一版：版本递增，历史不覆盖 --------------------------------
        second = b"// storage selftest v2\nmodule selftest; endmodule\n"
        ref2 = store.put_bytes(
            run_id=run_id,
            name="selftest_rtl",
            data=second,
            kind=ArtifactKind.RTL,
            media_type="text/x-systemverilog",
            filename="selftest.sv",
        )
        _check(ref2.version == 2, f"第二个版本应为 2，实际 {ref2.version}")
        rows = index.versions(run_id, "selftest_rtl")
        _check(len(rows) == 2, f"MySQL 应有 2 行，实际 {len(rows)}")
        _check(
            backend.exists(ref1.relative_path) and backend.exists(ref2.relative_path),
            "MinIO 里两个版本的对象都应存在",
        )
        manifest = store.manifest(run_id)
        _check(len(manifest) == 2, f"manifest 应来自 MySQL 且含 2 条，实际 {len(manifest)}")

        # ---- 3. 丢掉本地缓存：必须从 MinIO 物化回来 --------------------------
        local1 = store.path_of(ref1)
        _check(local1.is_relative_to(root), "本地路径越出验收根目录，拒绝删除")
        local1.unlink()
        _check(not local1.exists(), "本地缓存删除失败")
        restored = store.read_bytes(ref1)
        _check(restored == first, "从 MinIO 物化回来的内容与原始字节不一致")
        _check(local1.is_file(), "物化后本地文件应重新出现")

        # ---- 4. 篡改对象：物化时必须被 checksum 拦下 --------------------------
        # 先删本地缓存，否则读的是本地副本（本地副本的校验在 read_bytes 里另做）。
        local1.unlink()
        backend.put(ref1.relative_path, b"tampered!", media_type="text/plain")
        try:
            store.read_bytes(ref1)
        except ArtifactIntegrityError:
            tamper_detected = True
        else:
            tamper_detected = False
            raise CheckFailed("MinIO 对象被篡改后，物化回来没有报 checksum 错误")
        finally:
            # 无论断言结果如何都把原始字节写回，避免留下脏对象
            backend.put(ref1.relative_path, first, media_type=ref1.media_type)
        _check(not local1.exists(), "校验失败的物化不得在本地留下半成品")
        _check(store.read_bytes(ref1) == first, "恢复原始字节后仍读不出正确内容")

        summary = {
            "run_id": run_id,
            "versions": [rows[0].version, rows[1].version],
            "bucket_key": ref1.relative_path,
            "checksum": ref1.checksum,
            "mysql_rows": index.count(),
            "profile": settings.mysql.profile.value,
            "database": settings.mysql.database,
            "bucket": settings.minio.bucket,
            "pull_through_bytes": len(restored),
            "tamper_detected": tamper_detected,
            "local_root": str(root),
        }
    except CheckFailed as exc:
        print(f"FAIL  {exc}", file=sys.stderr)
        return 1
    else:
        for key, value in summary.items():
            print(f"{key}: {value}")
        print("PASS  存储分层验收通过（本地缓存 + MinIO 对象 + MySQL 元信息一致）")
        return 0


if __name__ == "__main__":
    sys.exit(main())
