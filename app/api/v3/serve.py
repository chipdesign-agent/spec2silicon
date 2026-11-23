"""企业 v3 服务入口（A 批）：只装配 v3，不挂载任何无 Scope 的旧入口。

与 ``scripts/serve_api.py``（v2 legacy 单机）并列存在，互不替代：

* 本入口只返回 :func:`create_v3_app` 构造的应用，路由全部在 ``/api/v3``；
* ``CDA_PLATFORM_LEGACY_API=1`` 时**拒绝启动**：A 批尚未实现"同一授权链的
  兼容适配器"，打开开关只会暴露无隔离的 v2 旁路，必须保持关闭；
* MySQL 平台库与 OIDC 任一缺失都在启动阶段失败（fail closed），不静默降级。

用法（容器内）::

    CDA_PLATFORM_MODE=enterprise python -m app.api.v3.serve --host 0.0.0.0 --port 8080
"""

from __future__ import annotations

import argparse
import os
import sys

from app.api.v3.app import create_v3_app
from app.api.v3.config import LEGACY_API_ENV, REPO_ROOT, EnterpriseSettings
from app.errors import ConfigurationError
from app.observability.logging import configure_logging
from app.runtime.env import ENV_FILE_NAME, env_file_path, load_env_file

DEFAULT_HOST = "127.0.0.1"
# 默认端口与 v2（8000）区分：避免把企业流量误发到 legacy 服务。
DEFAULT_PORT = 8080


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

    parser = argparse.ArgumentParser(description="启动 ChipDesign Agent 企业 v3 API")
    parser.add_argument("--host", default=os.environ.get("CDA_V3_HOST", DEFAULT_HOST))
    parser.add_argument(
        "--port",
        type=_port,
        default=_port(os.environ.get("CDA_V3_PORT", str(DEFAULT_PORT))),
    )
    parser.add_argument("--log-level", default="info", choices=["debug", "info", "warning"])
    args = parser.parse_args(argv)

    configure_logging()
    settings = EnterpriseSettings.from_env()
    if settings.legacy_api:
        raise ConfigurationError(
            f"{LEGACY_API_ENV}=1 不被企业模式接受：A 批没有同一授权链的兼容适配器，"
            "旧无 Scope 入口会形成旁路，请清除该开关",
            mode="enterprise",
        )

    application = create_v3_app(settings=settings)
    print(
        f"企业 API 监听 http://{args.host}:{args.port}（仅 /api/v3；OIDC 已配置；"
        f"存储 {settings.storage.backend}；会话 {settings.session_ttl_s}s）",
        file=sys.stderr,
    )

    import uvicorn  # 延迟导入：仅真正起服务时才需要

    uvicorn.run(application, host=args.host, port=args.port, log_level=args.log_level)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
