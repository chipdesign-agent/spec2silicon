"""鉴权模式（阶段 2）：``none`` / ``local_token`` / ``oidc`` 的唯一开关。

约束：

* 模式只由环境变量 ``CDA_AUTH_MODE`` 决定，默认 ``oidc``：与阶段 2 之前的
  部署完全一致，把开关改回 ``oidc`` 即回到旧鉴权路径；
* ``none`` 只用于单机/离线演示：请求映射为隐式的本地用户与其默认工作区，
  不产生 Cookie、也不接受任何令牌；它不改变授权链，本地用户仍要靠目录里的
  角色绑定才能操作；
* ``local_token`` 只用于开发：必须绑定回环地址（否则拒绝启动），令牌只存
  哈希，首次启动在终端打印一次性管理员令牌；
* 任何模式都不放宽 :mod:`app.security.authorization` 的裁决。
"""

from __future__ import annotations

from enum import StrEnum

from app.errors import ConfigurationError

AUTH_MODE_ENV = "CDA_AUTH_MODE"

#: 默认值与历史行为一致：OIDC 会话 + 服务令牌。
DEFAULT_AUTH_MODE = "oidc"


class AuthMode(StrEnum):
    """企业服务的三种鉴权入口。"""

    NONE = "none"
    LOCAL_TOKEN = "local_token"
    LOCAL = "local"
    OIDC = "oidc"


#: 本地模式固定使用的团队/项目；工作区 ID 按模式区分，避免共用同一行时
#: 所有者不一致（同一库可能先后用过两种模式）。
LOCAL_TENANT = "local"
LOCAL_PROJECT = "default"
LOCAL_WORKSPACE_NONE = "local"
LOCAL_WORKSPACE_TOKEN = "dev"
LOCAL_SUBJECT_NONE = "user:local"
LOCAL_SUBJECT_TOKEN = "user:local-admin"

_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost", "localhost.localdomain"})


def parse_auth_mode(raw: str | None) -> AuthMode:
    """解析 ``CDA_AUTH_MODE``；空值取默认，未知值直接失败（不猜）。"""

    candidate = (raw or "").strip().lower()
    if not candidate:
        return AuthMode(DEFAULT_AUTH_MODE)
    try:
        return AuthMode(candidate)
    except ValueError as exc:
        raise ConfigurationError(
            f"{AUTH_MODE_ENV} 只接受 none / local_token / local / oidc",
            env=AUTH_MODE_ENV,
            value=raw,
        ) from exc


def is_loopback_host(host: str) -> bool:
    """只认真正的回环名称/IP；``0.0.0.0``、容器服务名一律不算。"""

    return (host or "").strip().lower().strip("[]") in _LOOPBACK_HOSTS


def enforce_bind_host(mode: AuthMode, host: str) -> None:
    """``local_token`` 只允许回环绑定；其它模式由部署方自行决定监听地址。"""

    if mode in {AuthMode.LOCAL_TOKEN, AuthMode.NONE} and not is_loopback_host(host):
        raise ConfigurationError(
            "local_token 只用于本机开发：绑定地址必须是回环（127.0.0.1 / ::1 / localhost）",
            env=AUTH_MODE_ENV,
            host=host,
        )


def local_subject(mode: AuthMode) -> str | None:
    """本地模式使用的隐式主体；OIDC 模式没有隐式主体。"""

    if mode is AuthMode.NONE:
        return LOCAL_SUBJECT_NONE
    if mode is AuthMode.LOCAL_TOKEN:
        return LOCAL_SUBJECT_TOKEN
    return None


def local_workspace_id(mode: AuthMode) -> str | None:
    """本地模式默认工作区 ID；OIDC 模式没有默认工作区。"""

    if mode is AuthMode.NONE:
        return LOCAL_WORKSPACE_NONE
    if mode is AuthMode.LOCAL_TOKEN:
        return LOCAL_WORKSPACE_TOKEN
    return None


def subject_is_local(subject: str) -> bool:
    """是否为本模块创建的隐式主体（审计与诊断用）。"""

    return subject in {LOCAL_SUBJECT_NONE, LOCAL_SUBJECT_TOKEN}


__all__ = [
    "AUTH_MODE_ENV",
    "AuthMode",
    "DEFAULT_AUTH_MODE",
    "LOCAL_PROJECT",
    "LOCAL_SUBJECT_NONE",
    "LOCAL_SUBJECT_TOKEN",
    "LOCAL_TENANT",
    "LOCAL_WORKSPACE_NONE",
    "LOCAL_WORKSPACE_TOKEN",
    "enforce_bind_host",
    "is_loopback_host",
    "local_subject",
    "local_workspace_id",
    "parse_auth_mode",
    "subject_is_local",
]
