"""平台表初始化入口（阶段 2）：可重复执行，只建缺失的表，不改旧表。

用法（仓库根，已配置 ``CDA_MYSQL_*``）::

    python -m app.persistence.migrate

行为：

* 调 :meth:`PlatformDatabase.ensure_schema`，逐条执行 ``CREATE TABLE IF NOT
  EXISTS``；表已存在时不做任何改动，因此重复执行安全；
* 版本校验仍由 ``platform_schema`` 表负责：版本不一致直接失败，不自动升级；
* 本入口**只**负责建表，不写业务数据；本地模式的默认团队/工作区由服务启动时
  的 ``ensure_local_access`` 创建。
"""

from __future__ import annotations

import sys
from pathlib import Path

from app.errors import ConfigurationError
from app.observability.logging import configure_logging
from app.persistence.platform_db import SCHEMA_VERSION, PlatformDatabase, PlatformSettings
from app.runtime.env import ENV_FILE_NAME, env_file_path, load_env_file

REPO_ROOT = Path(__file__).resolve().parents[2]


def main(argv: list[str] | None = None) -> int:
    del argv  # 目前没有参数：避免把连接参数放到命令行（红线 7）
    configure_logging()
    # 与 app.api.v3.serve 一致：命令行环境变量优先，其次仓库根的 .env（值不回显）。
    env_path = env_file_path(REPO_ROOT / ENV_FILE_NAME)
    loaded = load_env_file(env_path) if env_path is not None else []
    if loaded:
        print(f"已从 .env 读取：{', '.join(loaded)}（值不回显）", file=sys.stderr)
    settings = PlatformSettings.from_env()
    if settings is None:
        raise ConfigurationError(
            "未配置平台数据库：需要 CDA_MYSQL_HOST / CDA_MYSQL_USER / CDA_MYSQL_DATABASE"
        )
    database = PlatformDatabase(settings)
    database.ensure_schema()
    print(
        f"平台表已就绪（schema v{SCHEMA_VERSION}）；已存在的表与数据未改动",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
