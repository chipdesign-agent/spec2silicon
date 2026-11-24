"""生成 / 校验存储分层（MySQL + MinIO）的本机凭据文件。

    python scripts/gen_storage_env.py                       # 首次生成；已存在则补齐缺项
    python scripts/gen_storage_env.py --data-root <wsl-ext4> # 显式指定 WSL ext4 数据根
    python scripts/gen_storage_env.py --force                # 仅轮换本机配置，不删除数据
    python scripts/gen_storage_env.py --check                # 只检查，不写任何文件

两处产物，职责不同：

* ``docker/.env.storage``：``docker compose --env-file`` 用，含 root 口令等建栈必需项，
  也是本机存储配置的唯一来源；
* 仓库根 ``.env`` 的标记块：``scripts/serve_api.py`` / ``scripts/workflow_v2.py`` 加载，
  只放应用真正会读的 ``CDA_*``（从上面那份派生，不手工维护第二份）。

红线 7：口令只在本机文件里，仓库里没有任何默认值；本脚本不打印口令。
"""

from __future__ import annotations

import argparse
import contextlib
import os
import secrets
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
STORAGE_ENV_PATH = REPO_ROOT / "docker" / ".env.storage"
ROOT_ENV_PATH = REPO_ROOT / ".env"

BLOCK_BEGIN = "# >>> storage (Phase 7) 由 scripts/gen_storage_env.py 写入，勿手改 >>>"
BLOCK_END = "# <<< storage (Phase 7) <<<"

DATA_ROOT_ENV = "CDA_STORAGE_DATA_ROOT"

#: 固定值；数据根与真实口令由本机配置/随机生成补足。
FIXED = {
    "CDA_STORAGE_BACKEND": "minio+mysql",
    "CDA_MYSQL_PROFILE": "main",
    "CDA_MYSQL_MAIN_HOST": "127.0.0.1",
    "CDA_MYSQL_MAIN_PORT": "3306",
    "CDA_MYSQL_MAIN_DATABASE": "cda_main",
    "CDA_MYSQL_MAIN_USER": "cda_main_runtime",
    "CDA_MYSQL_MAIN_MIGRATION_USER": "cda_main_migrate",
    "CDA_MYSQL_TEST_HOST": "127.0.0.1",
    "CDA_MYSQL_TEST_PORT": "3306",
    "CDA_MYSQL_TEST_DATABASE": "cda_test",
    "CDA_MYSQL_TEST_USER": "cda_test_runtime",
    "CDA_MYSQL_TEST_MIGRATION_USER": "cda_test_migrate",
    "CDA_MYSQL_SCRATCH_HOST": "127.0.0.1",
    "CDA_MYSQL_SCRATCH_PORT": "3306",
    "CDA_MYSQL_SCRATCH_DATABASE": "cda_scratch",
    "CDA_MYSQL_SCRATCH_USER": "cda_scratch_runtime",
    "CDA_MYSQL_SCRATCH_MIGRATION_USER": "cda_scratch_migrate",
    "CDA_MYSQL_TABLE": "artifacts",
    "CDA_MINIO_ACCESS_KEY": "cda-artifacts",
    "CDA_MINIO_MAIN_BUCKET": "cda-artifacts-main",
    "CDA_MINIO_TEST_BUCKET": "cda-artifacts-test",
    "CDA_MINIO_SCRATCH_BUCKET": "cda-artifacts-scratch",
    "CDA_MINIO_MAIN_QUOTA_GIB": "100",
    "CDA_MINIO_TEST_QUOTA_GIB": "20",
    "CDA_MINIO_SCRATCH_QUOTA_GIB": "20",
    "CDA_MINIO_PORT": "9000",
    "CDA_MINIO_CONSOLE_PORT": "9001",
    "CDA_MINIO_SECURE": "0",
}

#: 只有这些键是随机生成的；root 口令不写入仓库根 .env。
SECRET_KEYS = (
    "CDA_MYSQL_ROOT_PASSWORD",
    "CDA_MYSQL_MAIN_PASSWORD",
    "CDA_MYSQL_MAIN_MIGRATION_PASSWORD",
    "CDA_MYSQL_TEST_PASSWORD",
    "CDA_MYSQL_TEST_MIGRATION_PASSWORD",
    "CDA_MYSQL_SCRATCH_PASSWORD",
    "CDA_MYSQL_SCRATCH_MIGRATION_PASSWORD",
    "CDA_MINIO_SECRET_KEY",
)

#: docker/.env.storage 的键顺序（Compose 与管理 CLI 共用）。
STORAGE_KEYS = (
    "CDA_STORAGE_BACKEND",
    "CDA_MYSQL_ROOT_PASSWORD",
    "CDA_MYSQL_PROFILE",
    "CDA_MYSQL_MAIN_HOST",
    "CDA_MYSQL_MAIN_PORT",
    "CDA_MYSQL_MAIN_USER",
    "CDA_MYSQL_MAIN_PASSWORD",
    "CDA_MYSQL_MAIN_DATABASE",
    "CDA_MYSQL_MAIN_MIGRATION_USER",
    "CDA_MYSQL_MAIN_MIGRATION_PASSWORD",
    "CDA_MYSQL_TEST_HOST",
    "CDA_MYSQL_TEST_PORT",
    "CDA_MYSQL_TEST_USER",
    "CDA_MYSQL_TEST_PASSWORD",
    "CDA_MYSQL_TEST_DATABASE",
    "CDA_MYSQL_TEST_MIGRATION_USER",
    "CDA_MYSQL_TEST_MIGRATION_PASSWORD",
    "CDA_MYSQL_SCRATCH_HOST",
    "CDA_MYSQL_SCRATCH_PORT",
    "CDA_MYSQL_SCRATCH_USER",
    "CDA_MYSQL_SCRATCH_PASSWORD",
    "CDA_MYSQL_SCRATCH_DATABASE",
    "CDA_MYSQL_SCRATCH_MIGRATION_USER",
    "CDA_MYSQL_SCRATCH_MIGRATION_PASSWORD",
    "CDA_MYSQL_TABLE",
    "CDA_MINIO_ENDPOINT",
    "CDA_MINIO_ACCESS_KEY",
    "CDA_MINIO_SECRET_KEY",
    "CDA_MINIO_MAIN_BUCKET",
    "CDA_MINIO_TEST_BUCKET",
    "CDA_MINIO_SCRATCH_BUCKET",
    "CDA_MINIO_MAIN_QUOTA_GIB",
    "CDA_MINIO_TEST_QUOTA_GIB",
    "CDA_MINIO_SCRATCH_QUOTA_GIB",
    "CDA_MINIO_SECURE",
    "CDA_MINIO_PORT",
    "CDA_MINIO_CONSOLE_PORT",
    DATA_ROOT_ENV,
)

#: 仓库根 .env 标记块：应用与显式迁移 CLI 读取，不含 root 口令和容量参数。
APP_KEYS = (
    "CDA_STORAGE_BACKEND",
    "CDA_MYSQL_PROFILE",
    "CDA_MYSQL_MAIN_HOST",
    "CDA_MYSQL_MAIN_PORT",
    "CDA_MYSQL_MAIN_USER",
    "CDA_MYSQL_MAIN_PASSWORD",
    "CDA_MYSQL_MAIN_DATABASE",
    "CDA_MYSQL_MAIN_MIGRATION_USER",
    "CDA_MYSQL_MAIN_MIGRATION_PASSWORD",
    "CDA_MYSQL_TEST_HOST",
    "CDA_MYSQL_TEST_PORT",
    "CDA_MYSQL_TEST_USER",
    "CDA_MYSQL_TEST_PASSWORD",
    "CDA_MYSQL_TEST_DATABASE",
    "CDA_MYSQL_TEST_MIGRATION_USER",
    "CDA_MYSQL_TEST_MIGRATION_PASSWORD",
    "CDA_MYSQL_SCRATCH_HOST",
    "CDA_MYSQL_SCRATCH_PORT",
    "CDA_MYSQL_SCRATCH_USER",
    "CDA_MYSQL_SCRATCH_PASSWORD",
    "CDA_MYSQL_SCRATCH_DATABASE",
    "CDA_MYSQL_SCRATCH_MIGRATION_USER",
    "CDA_MYSQL_SCRATCH_MIGRATION_PASSWORD",
    "CDA_MYSQL_TABLE",
    "CDA_MINIO_ENDPOINT",
    "CDA_MINIO_ACCESS_KEY",
    "CDA_MINIO_SECRET_KEY",
    "CDA_MINIO_MAIN_BUCKET",
    "CDA_MINIO_TEST_BUCKET",
    "CDA_MINIO_SCRATCH_BUCKET",
    "CDA_MINIO_SECURE",
)


def _token(nbytes: int = 24) -> str:
    """URL-safe 随机串：只含 [A-Za-z0-9_-]，对 shell / YAML / 连接串都安全。"""
    return secrets.token_urlsafe(nbytes)


def _default_data_root() -> str:
    """从显式配置或 WSL/Linux 的 XDG/HOME 推导 ext4 数据根。"""

    explicit = (os.environ.get(DATA_ROOT_ENV) or "").strip()
    if explicit:
        return explicit
    wsl_home = (os.environ.get("CDA_WSL_HOME") or "").strip()
    if wsl_home:
        return (
            Path(wsl_home) / ".local" / "share" / "chipdesign-agent" / "storage"
        ).as_posix()
    if os.name != "posix":
        raise ValueError(
            "Windows 上生成存储配置时必须显式设置 CDA_STORAGE_DATA_ROOT，"
            "或设置 CDA_WSL_HOME 为 WSL ext4 首页的 UNC 路径"
        )
    home = Path.home()
    if str(home).startswith("/mnt/"):
        raise ValueError(
            "当前 HOME 位于 /mnt/* drvfs；请用 CDA_STORAGE_DATA_ROOT 指定 WSL ext4 路径"
        )
    base = Path(os.environ.get("XDG_DATA_HOME") or (home / ".local" / "share"))
    return (base / "chipdesign-agent" / "storage").as_posix()


def _validate_data_root(value: str) -> str:
    raw = (value or "").strip()
    if not raw:
        raise ValueError("缺少 CDA_STORAGE_DATA_ROOT")
    path = Path(raw).expanduser()
    if not path.is_absolute():
        raise ValueError("CDA_STORAGE_DATA_ROOT 必须是绝对路径")
    normalized = path.as_posix()
    lowered = normalized.casefold()
    if lowered.startswith("/mnt/") or lowered.startswith("//mnt/"):
        raise ValueError("CDA_STORAGE_DATA_ROOT 不能位于 /mnt/* drvfs")
    if os.name == "nt" and not normalized.startswith("//"):
        raise ValueError(
            "Windows 上 CDA_STORAGE_DATA_ROOT 必须使用 WSL UNC 路径"
        )
    return normalized


def _resolve_data_root(values: dict[str, str], override: str | None) -> str:
    candidate = (override or values.get(DATA_ROOT_ENV) or _default_data_root()).strip()
    return _validate_data_root(candidate)


def _read_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        text = line.strip()
        if not text or text.startswith("#") or "=" not in text:
            continue
        key, _, value = text.partition("=")
        values[key.strip()] = value.strip()
    return values


def _derive(values: dict[str, str]) -> dict[str, str]:
    """补上由其它键推导出来的项，保证两份文件永远指向同一个端口。"""
    derived = dict(values)
    # MinIO 与 MySQL 都只发布在本机回环地址上（见 docker/storage.compose.yml 的 ports）
    derived["CDA_MINIO_ENDPOINT"] = f"127.0.0.1:{derived['CDA_MINIO_PORT']}"
    return derived


def _storage_env_text(values: dict[str, str]) -> str:
    lines = [
        "# 由 scripts/gen_storage_env.py 生成，不入库（.gitignore: docker/.env.storage）。",
        "# --force 只轮换本机配置，不删除数据目录；已初始化账号需另行 ALTER USER 后才能换口令。",
        "# 数据根必须是 WSL ext4/原生 Linux 路径；旧命名卷不会自动迁移或删除。",
        "# 只改端口：改这里的 CDA_*_PORT 后重跑本脚本（仓库根 .env 会同步），再重建容器。",
        "",
    ]
    for key in STORAGE_KEYS:
        lines.append(f"{key}={values[key]}")
    return "\n".join(lines) + "\n"


def _app_env_text(values: dict[str, str]) -> str:
    lines = [
        BLOCK_BEGIN,
        "# 与 docker/.env.storage 同源；要改端口/口令请改那份并重跑 make storage-env。",
        "# profile 默认 main；test/scratch 只读各自 CDA_MYSQL_<PROFILE>_*，不回退 main。",
        "# 改回纯本地：把 CDA_STORAGE_BACKEND 改成 local，并清掉本块其余 CDA_* 行。",
    ]
    for key in APP_KEYS:
        lines.append(f"{key}={values[key]}")
    lines.append(BLOCK_END)
    return "\n".join(lines) + "\n"


def _strip_block(text: str) -> str:
    kept: list[str] = []
    inside = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped == BLOCK_BEGIN:
            inside = True
            continue
        if stripped == BLOCK_END:
            inside = False
            continue
        if not inside:
            kept.append(line)
    while kept and not kept[-1].strip():
        kept.pop()
    return "\n".join(kept)


def _write_if_changed(path: Path, text: str) -> bool:
    if path.is_file():
        try:
            if path.read_text(encoding="utf-8-sig") == text:
                return False
        except (OSError, UnicodeDecodeError):
            pass
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    # /mnt/c 是 drvfs，chmod 不生效，失败不算错误
    with contextlib.suppress(OSError):
        path.chmod(0o600)
    return True


def _sync_root_env(values: dict[str, str]) -> bool:
    """把标记块写进仓库根 .env；返回是否改动了文件。"""
    existing = ROOT_ENV_PATH.read_text(encoding="utf-8-sig") if ROOT_ENV_PATH.is_file() else ""
    body = _strip_block(existing)
    block = _app_env_text(values)
    merged = (body + "\n\n" if body else "") + block
    return _write_if_changed(ROOT_ENV_PATH, merged)


def _missing_app_keys(values: dict[str, str]) -> list[str]:
    return [key for key in APP_KEYS if not values.get(key)]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="生成 / 校验存储凭据文件")
    parser.add_argument("--force", action="store_true", help="仅轮换本机配置，不删除数据目录")
    parser.add_argument("--check", action="store_true", help="只检查，不写文件")
    parser.add_argument(
        "--data-root",
        default=None,
        help="WSL ext4/原生 Linux 绝对路径；未提供时从配置或 XDG/HOME 推导",
    )
    args = parser.parse_args(argv)

    current = _read_env_file(STORAGE_ENV_PATH)
    if args.check:
        if not current:
            print(f"缺少 {STORAGE_ENV_PATH.relative_to(REPO_ROOT)}；先跑 make storage-env")
            return 1
        missing = [key for key in STORAGE_KEYS if not current.get(key)]
        if missing:
            print(f"{STORAGE_ENV_PATH.name} 缺项：{', '.join(missing)}")
            return 1
        try:
            _validate_data_root(current.get(DATA_ROOT_ENV, ""))
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        missing = _missing_app_keys(_read_env_file(ROOT_ENV_PATH))
        if missing:
            print(f"仓库根 .env 缺项：{', '.join(missing)}；跑 make storage-env 同步")
            return 1
        print(f"OK  {STORAGE_ENV_PATH.relative_to(REPO_ROOT)} 与仓库根 .env 均已就绪")
        return 0

    values = {key: FIXED[key] for key in FIXED}
    if current and not args.force:
        values.update({key: value for key, value in current.items() if value})
    for key in SECRET_KEYS:
        if not values.get(key):
            values[key] = _token()
    try:
        values[DATA_ROOT_ENV] = _resolve_data_root(values, args.data_root)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    values = _derive(values)

    changed = _write_if_changed(STORAGE_ENV_PATH, _storage_env_text(values))
    state = "已写入" if changed else "无变化"
    print(f"{STORAGE_ENV_PATH.relative_to(REPO_ROOT)}：{state}（口令未打印）")
    synced = _sync_root_env(values)
    print(f"仓库根 .env 标记块：{'已更新' if synced else '无变化'}")
    print("下一步：make storage-up，然后按 docs/runbook.md 执行 make db-init PROFILE=test")
    return 0


if __name__ == "__main__":
    sys.exit(main())
