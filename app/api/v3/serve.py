"""企业 v3 服务入口（A 批 + 阶段 2 鉴权模式）。

与 ``scripts/serve_api.py``（v2 legacy 单机）并列存在，互不替代：

* 本入口只返回 :func:`create_v3_app` 构造的应用，路由全部在 ``/api/v3``；
* ``CDA_PLATFORM_LEGACY_API=1`` 时**拒绝启动**：尚未实现"同一授权链的兼容
  适配器"，打开开关只会暴露无隔离的 v2 旁路，必须保持关闭；
* ``CDA_AUTH_MODE`` 选择鉴权模式的入口：``oidc``（默认，与历史一致）需要
  OIDC 配置；``local_token`` 只允许绑定回环地址，首次启动在这里打印一次性
  管理员令牌（明文只出现一次，数据库只存哈希）；``none`` 映射为隐式本地用户；
* MySQL 平台库缺失时启动阶段失败（fail closed），不静默降级。

用法（本机开发）::

    CDA_AUTH_MODE=local_token python -m app.api.v3.serve --host 127.0.0.1 --port 8001
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import MutableMapping
from pathlib import Path

from fastapi import FastAPI

from app.api.v3.app import create_v3_app, issue_local_bootstrap_token
from app.api.v3.config import LEGACY_API_ENV, REPO_ROOT, EnterpriseSettings
from app.errors import ConfigurationError
from app.observability.logging import configure_logging
from app.runtime.env import ENV_FILE_ENV, ENV_FILE_NAME, load_env_file
from app.security.auth_mode import AuthMode
from app.security.local_account import DEFAULT_LOCAL_DEV_ENV_FILE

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


def announce_local_bootstrap(application: FastAPI) -> str | None:
    """首启提示：返回打印过的明文（测试用），不需要打印时返回 ``None``。

    明文只写终端，不进结构化日志；返回值不落盘，调用方也不得持久化。
    """

    token = issue_local_bootstrap_token(application)
    if token is None:
        return None
    print(
        "本地开发令牌（只显示这一次，使用后失效）：\n"
        f"  {token}\n"
        "用它请求 /api/v3 的受保护接口（Authorization: Bearer <令牌>），"
        "或先换取长期服务令牌；不要粘贴到工单或聊天记录里。",
        file=sys.stderr,
    )
    return token


def load_service_environment(
    *,
    repo_root: Path = REPO_ROOT,
    local_dev_env_file: Path = DEFAULT_LOCAL_DEV_ENV_FILE,
    env: MutableMapping[str, str] | None = None,
) -> list[tuple[str, list[str]]]:
    """按优先级加载服务环境，返回来源标签与实际写入的键名。

    进程环境始终最高；未显式指定 ``CHIPDESIGN_ENV_FILE`` 时，仓库外的本地开发者
    凭据先于仓库 ``.env`` 加载。显式路径只加载该文件，空字符串完全禁用文件加载。
    返回值不含任何配置值，调用方可以安全打印。
    """

    mapping = os.environ if env is None else env
    explicit = mapping.get(ENV_FILE_ENV)
    if explicit is not None:
        raw = explicit.strip()
        if not raw:
            return []
        applied = load_env_file(Path(raw).expanduser(), env=mapping)
        return [("指定环境文件", applied)] if applied else []

    loaded: list[tuple[str, list[str]]] = []
    for label, path in (
        ("仓库外本地开发者凭据", local_dev_env_file),
        ("仓库 .env", repo_root / ENV_FILE_NAME),
    ):
        applied = load_env_file(path, env=mapping)
        if applied:
            loaded.append((label, applied))
    return loaded


def _announce_environment_sources(loaded: list[tuple[str, list[str]]]) -> None:
    for label, keys in loaded:
        print(f"已从{label}读取：{', '.join(keys)}（值不回显）", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    _announce_environment_sources(load_service_environment())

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
            f"{LEGACY_API_ENV}=1 不被企业模式接受：没有同一授权链的兼容适配器，"
            "旧无 Scope 入口会形成旁路，请清除该开关",
            mode="enterprise",
        )

    application = create_v3_app(settings=settings, bind_host=args.host)
    auth_state = (
        "OIDC 已配置" if settings.auth_mode is AuthMode.OIDC else f"鉴权 {settings.auth_mode.value}"
    )
    print(
        f"企业 API 监听 http://{args.host}:{args.port}（仅 /api/v3；{auth_state}；"
        f"存储 {settings.storage.backend}；会话 {settings.session_ttl_s}s）",
        file=sys.stderr,
    )
    announce_local_bootstrap(application)

    import uvicorn  # 延迟导入：仅真正起服务时才需要

    uvicorn.run(application, host=args.host, port=args.port, log_level=args.log_level, proxy_headers=False, access_log=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
