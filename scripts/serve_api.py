"""启动 ChipDesign Agent 的 HTTP 服务（Phase 6）。

用法（WSL 内）::

    ~/.venvs/cda/bin/python scripts/serve_api.py
    ~/.venvs/cda/bin/python scripts/serve_api.py --host 127.0.0.1 --port 8000

默认只监听回环地址；要对外开放必须显式 ``--host 0.0.0.0`` **并且**设置
``CHIPDESIGN_API_TOKEN``（否则任何人都能提交任务，见 docs/security.md）。

环境变量：``CHIPDESIGN_API_HOST`` / ``CHIPDESIGN_API_PORT`` / ``CHIPDESIGN_API_TOKEN`` /
``CHIPDESIGN_API_WORKERS`` / ``CHIPDESIGN_API_MAX_PENDING`` / ``EDA_ISOLATION`` /
``EDA_DOCKER_IMAGE``。项目根 ``.env`` 会自动加载（命令行环境变量优先，
``CHIPDESIGN_ENV_FILE=`` 可禁用）。
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import uvicorn  # noqa: E402

from app.api.app import create_app  # noqa: E402
from app.observability.logging import configure_logging  # noqa: E402
from app.runtime.env import (  # noqa: E402
    ENV_FILE_NAME,
    env_file_path,
    load_env_file,
)

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8000


def _port(raw: str) -> int:
    try:
        value = int(raw)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"端口必须是整数：{raw!r}") from exc
    if not 1 <= value <= 65535:
        raise argparse.ArgumentTypeError(f"端口必须在 1..65535：{value}")
    return value


def main(argv: list[str] | None = None) -> int:
    env_path = env_file_path(REPO_ROOT / ENV_FILE_NAME)
    loaded = load_env_file(env_path) if env_path is not None else []
    if loaded:
        print(f"已从 .env 读取：{', '.join(loaded)}（值不回显）", file=sys.stderr)

    parser = argparse.ArgumentParser(description="启动 ChipDesign Agent HTTP API")
    parser.add_argument(
        "--host", default=os.environ.get("CHIPDESIGN_API_HOST", DEFAULT_HOST)
    )
    parser.add_argument(
        "--port",
        type=_port,
        default=_port(os.environ.get("CHIPDESIGN_API_PORT", str(DEFAULT_PORT))),
    )
    parser.add_argument("--log-level", default="info", choices=["debug", "info", "warning"])
    args = parser.parse_args(argv)

    configure_logging()
    app = create_app()
    print(
        f"API 监听 http://{args.host}:{args.port}（鉴权："
        f"{'Bearer Token' if app.state.settings.token else '未启用'}；"
        "接口文档见 /docs，工具与隔离状态见 /health）",
        file=sys.stderr,
    )
    uvicorn.run(app, host=args.host, port=args.port, log_level=args.log_level)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
