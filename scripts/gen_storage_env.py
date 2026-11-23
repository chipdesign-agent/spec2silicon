"""生成 / 校验存储分层（MySQL + MinIO）的本机凭据文件。

    python scripts/gen_storage_env.py            # 首次生成；已存在则补齐缺项
    python scripts/gen_storage_env.py --force    # 重新生成（旧口令作废，需重建数据卷）
    python scripts/gen_storage_env.py --check    # 只检查，不写任何文件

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
import secrets
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
STORAGE_ENV_PATH = REPO_ROOT / "docker" / ".env.storage"
ROOT_ENV_PATH = REPO_ROOT / ".env"

BLOCK_BEGIN = "# >>> storage (Phase 7) 由 scripts/gen_storage_env.py 写入，勿手改 >>>"
BLOCK_END = "# <<< storage (Phase 7) <<<"

#: 固定值（含容器内口令校验所需的 root 口令之外的一切）
FIXED = {
    "CDA_STORAGE_BACKEND": "minio+mysql",
    "CDA_MYSQL_HOST": "127.0.0.1",
    "CDA_MYSQL_PORT": "3306",
    "CDA_MYSQL_DATABASE": "chipdesign",
    "CDA_MYSQL_USER": "cda",
    "CDA_MYSQL_TABLE": "artifacts",
    "CDA_MINIO_ACCESS_KEY": "cda-artifacts",
    "CDA_MINIO_BUCKET": "chipdesign-artifacts",
    "CDA_MINIO_PORT": "9000",
    "CDA_MINIO_CONSOLE_PORT": "9001",
    "CDA_MINIO_SECURE": "0",
}

#: 只有这些键是随机生成的
SECRET_KEYS = ("CDA_MYSQL_ROOT_PASSWORD", "CDA_MYSQL_PASSWORD", "CDA_MINIO_SECRET_KEY")

#: docker/.env.storage 的键顺序（compose 建栈 + 应用读取都在这一份里）
STORAGE_KEYS = (
    "CDA_STORAGE_BACKEND",
    "CDA_MYSQL_ROOT_PASSWORD",
    "CDA_MYSQL_HOST",
    "CDA_MYSQL_PORT",
    "CDA_MYSQL_DATABASE",
    "CDA_MYSQL_USER",
    "CDA_MYSQL_PASSWORD",
    "CDA_MYSQL_TABLE",
    "CDA_MINIO_ENDPOINT",
    "CDA_MINIO_ACCESS_KEY",
    "CDA_MINIO_SECRET_KEY",
    "CDA_MINIO_BUCKET",
    "CDA_MINIO_SECURE",
    "CDA_MINIO_PORT",
    "CDA_MINIO_CONSOLE_PORT",
)

#: 仓库根 .env 标记块里的键顺序（只有应用会读的那些）
APP_KEYS = (
    "CDA_STORAGE_BACKEND",
    "CDA_MYSQL_HOST",
    "CDA_MYSQL_PORT",
    "CDA_MYSQL_USER",
    "CDA_MYSQL_PASSWORD",
    "CDA_MYSQL_DATABASE",
    "CDA_MYSQL_TABLE",
    "CDA_MINIO_ENDPOINT",
    "CDA_MINIO_ACCESS_KEY",
    "CDA_MINIO_SECRET_KEY",
    "CDA_MINIO_BUCKET",
    "CDA_MINIO_SECURE",
)


def _token(nbytes: int = 24) -> str:
    """URL-safe 随机串：只含 [A-Za-z0-9_-]，对 shell / YAML / 连接串都安全。"""
    return secrets.token_urlsafe(nbytes)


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
        "# 口令作废会怎样：MySQL 只在数据卷初始化时读 root 口令，MinIO 每次启动都读 root 口令，",
        "# 所以 --force 重新生成后必须 `make storage-down storage-purge` 再 `make storage-up`。",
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
    parser.add_argument("--force", action="store_true", help="覆盖已存在的 docker/.env.storage")
    parser.add_argument("--check", action="store_true", help="只检查，不写文件")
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
    values = _derive(values)

    changed = _write_if_changed(STORAGE_ENV_PATH, _storage_env_text(values))
    state = "已写入" if changed else "无变化"
    print(f"{STORAGE_ENV_PATH.relative_to(REPO_ROOT)}：{state}（口令未打印）")
    synced = _sync_root_env(values)
    print(f"仓库根 .env 标记块：{'已更新' if synced else '无变化'}")
    print("下一步：make storage-up")
    return 0


if __name__ == "__main__":
    sys.exit(main())
