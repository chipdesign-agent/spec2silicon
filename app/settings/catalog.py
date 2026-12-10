"""设置项目录：键名、作用域、类型与敏感标记的唯一来源（阶段 7）。

设置值来自管理界面，存储层不能"什么键都收"：

* 未登记的键一律拒绝：拼错的键静默落库，读取端永远读不到，排查成本极高；
* 敏感项只能按密文存，非敏感项不允许塞密文，避免"以为加密了其实没加"；
* 作用域写死在目录里：管理员项不接受个人作用域，个人连接不允许写成租户级，
  否则要么越权可见，要么把一个人的凭据发给全租户；
* 数值项在这里给绝对边界，服务端上限（环境变量）只能更窄，不能更宽。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from app.errors import InvalidRequestError


class SettingSection(StrEnum):
    """设置页分区；``audit`` 只有查询入口，不是可写入的设置项。"""

    CONNECTION = "connection"
    MODEL = "llm"
    BACKEND = "backend"
    RESOURCES = "resources"
    TOKENS = "tokens"
    IDENTITY = "identity"


class SettingScope(StrEnum):
    """租户级（管理员维护、全租户生效）或个人级（仅本人可见）。"""

    TENANT = "tenant"
    PERSONAL = "personal"


class SettingKind(StrEnum):
    TEXT = "text"
    BOOL = "bool"
    INT = "int"


@dataclass(frozen=True)
class SettingSpec:
    """一项设置的登记信息；``normalize`` 是写入前唯一的格式闸门。"""

    key: str
    section: SettingSection
    title: str
    description: str
    scope: SettingScope
    kind: SettingKind = SettingKind.TEXT
    secret: bool = False
    choices: tuple[str, ...] = ()
    min_value: int | None = None
    max_value: int | None = None
    max_length: int = 512

    def normalize(self, raw: object) -> str | int | bool:
        """把界面传入的原始值规范成可落库的标量；非法值直接拒绝。"""

        if self.kind is SettingKind.TEXT:
            if not isinstance(raw, str):
                raise InvalidRequestError(
                    f"{self.title}必须是字符串", key=self.key, received=type(raw).__name__
                )
            text = raw.strip()
            if not text:
                raise InvalidRequestError(f"{self.title}不能为空", key=self.key)
            if len(text) > self.max_length:
                raise InvalidRequestError(
                    f"{self.title}过长", key=self.key, limit=self.max_length
                )
            if self.choices and text not in self.choices:
                raise InvalidRequestError(
                    f"{self.title}取值不在允许范围",
                    key=self.key,
                    choices=list(self.choices),
                )
            return text
        if self.kind is SettingKind.BOOL:
            if not isinstance(raw, bool):
                raise InvalidRequestError(
                    f"{self.title}必须是布尔值", key=self.key, received=type(raw).__name__
                )
            return raw
        # bool 是 int 的子类：True 不能被当成 1 落库。
        if isinstance(raw, bool) or not isinstance(raw, int):
            raise InvalidRequestError(
                f"{self.title}必须是整数", key=self.key, received=type(raw).__name__
            )
        if self.min_value is not None and raw < self.min_value:
            raise InvalidRequestError(
                f"{self.title}不能小于 {self.min_value}", key=self.key, value=raw
            )
        if self.max_value is not None and raw > self.max_value:
            raise InvalidRequestError(
                f"{self.title}不能大于 {self.max_value}", key=self.key, value=raw
            )
        return raw


#: 与 ``app.scheduling.models`` 的预设保持一致；单元测试守住漂移。
RESOURCE_PROFILE_CHOICES = ("light", "standard", "high_memory")
#: 与 ``app.scheduling.models.HARD_RESOURCE_LIMITS`` 一致：设置只能更窄。
MAX_SETTABLE_CPUS = 8
MAX_SETTABLE_MEMORY_MIB = 16 * 1024

_SETTINGS: tuple[SettingSpec, ...] = (
    # ---------------------------------------------------------------- 我的连接
    SettingSpec(
        key="connection.base_url",
        section=SettingSection.CONNECTION,
        title="我的模型地址",
        description="仅本人使用；留空表示跟随服务端默认模型。",
        scope=SettingScope.PERSONAL,
        max_length=2048,
    ),
    SettingSpec(
        key="connection.model",
        section=SettingSection.CONNECTION,
        title="我的模型名",
        description="仅本人使用；与上面的地址配套。",
        scope=SettingScope.PERSONAL,
        max_length=200,
    ),
    SettingSpec(
        key="connection.api_key",
        section=SettingSection.CONNECTION,
        title="我的 API Key",
        description="加密保存，只回显末四位。",
        scope=SettingScope.PERSONAL,
        secret=True,
        max_length=512,
    ),
    # ---------------------------------------------------------------- 模型
    SettingSpec(
        key="llm.base_url",
        section=SettingSection.MODEL,
        title="模型服务地址",
        description="租户级默认；必须是 https（本机回环除外），禁止跨域重定向。",
        scope=SettingScope.TENANT,
        max_length=2048,
    ),
    SettingSpec(
        key="llm.model",
        section=SettingSection.MODEL,
        title="模型名",
        description="租户级默认模型标识。",
        scope=SettingScope.TENANT,
        max_length=200,
    ),
    SettingSpec(
        key="llm.api_key",
        section=SettingSection.MODEL,
        title="模型 API Key",
        description="加密保存，只回显末四位；不会写入日志或运行记录。",
        scope=SettingScope.TENANT,
        secret=True,
        max_length=512,
    ),
    SettingSpec(
        key="llm.max_calls_per_run",
        section=SettingSection.MODEL,
        title="单次运行调用上限",
        description="一次运行内允许的模型调用次数；未配置表示不设上限，环境变量 LLM_MAX_CALLS_PER_RUN 可作为默认值。",
        scope=SettingScope.TENANT,
        kind=SettingKind.INT,
        min_value=1,
        max_value=10000,
    ),
    SettingSpec(
        key="llm.timeout_s",
        section=SettingSection.MODEL,
        title="模型请求超时",
        description="单次 HTTP 请求的超时秒数；超时后触发重试或失败。",
        scope=SettingScope.TENANT,
        kind=SettingKind.INT,
        min_value=5,
        max_value=600,
    ),
    SettingSpec(
        key="llm.max_concurrency",
        section=SettingSection.MODEL,
        title="最大并发请求",
        description="同一租户同时发出的模型请求上限；超出排队等待。",
        scope=SettingScope.TENANT,
        kind=SettingKind.INT,
        min_value=1,
        max_value=100,
    ),
    SettingSpec(
        key="llm.max_retries",
        section=SettingSection.MODEL,
        title="最大重试次数",
        description="可重试错误（超时、429、5xx）的最大重试次数；不重试认证失败或参数错误。",
        scope=SettingScope.TENANT,
        kind=SettingKind.INT,
        min_value=0,
        max_value=10,
    ),
    # ---------------------------------------------------------------- 执行后端
    SettingSpec(
        key="backend.default",
        section=SettingSection.BACKEND,
        title="默认执行后端",
        description="docker 为隔离执行；local 只在服务端显式允许时可用。",
        scope=SettingScope.TENANT,
        choices=("docker", "local"),
        max_length=16,
    ),
    SettingSpec(
        key="backend.allow_local",
        section=SettingSection.BACKEND,
        title="允许本地执行",
        description="关闭时 local 后端一律拒绝，结果标注 isolation: none。",
        scope=SettingScope.TENANT,
        kind=SettingKind.BOOL,
    ),
    # ---------------------------------------------------------------- 资源档位
    SettingSpec(
        key="resources.profile",
        section=SettingSection.RESOURCES,
        title="默认资源档位",
        description="新建运行的默认档位；单次请求仍可更窄。",
        scope=SettingScope.TENANT,
        choices=RESOURCE_PROFILE_CHOICES,
        max_length=32,
    ),
    SettingSpec(
        key="resources.max_cpus",
        section=SettingSection.RESOURCES,
        title="CPU 上限",
        description=f"服务端允许的最大 CPU 数（不超过 {MAX_SETTABLE_CPUS}）。",
        scope=SettingScope.TENANT,
        kind=SettingKind.INT,
        min_value=1,
        max_value=MAX_SETTABLE_CPUS,
    ),
    SettingSpec(
        key="resources.max_memory_mib",
        section=SettingSection.RESOURCES,
        title="内存上限",
        description=f"服务端允许的最大内存（MiB，不超过 {MAX_SETTABLE_MEMORY_MIB}）。",
        scope=SettingScope.TENANT,
        kind=SettingKind.INT,
        min_value=512,
        max_value=MAX_SETTABLE_MEMORY_MIB,
    ),
    # ---------------------------------------------------------------- 用户与令牌
    SettingSpec(
        key="tokens.quota_per_user",
        section=SettingSection.TOKENS,
        title="每用户令牌配额",
        description="同一用户同时有效的本地令牌上限。",
        scope=SettingScope.TENANT,
        kind=SettingKind.INT,
        min_value=1,
        max_value=1000,
    ),
    SettingSpec(
        key="tokens.recovery_minutes",
        section=SettingSection.TOKENS,
        title="配额恢复时间",
        description="令牌回收后额度恢复所需的分钟数。",
        scope=SettingScope.TENANT,
        kind=SettingKind.INT,
        min_value=1,
        max_value=7 * 24 * 60,
    ),
    # ---------------------------------------------------------------- 身份认证
    SettingSpec(
        key="identity.oidc_issuer",
        section=SettingSection.IDENTITY,
        title="OIDC Issuer",
        description="IdP 的 issuer URL；必须是 https（回环地址除外）。",
        scope=SettingScope.TENANT,
        max_length=2048,
    ),
    SettingSpec(
        key="identity.oidc_client_id",
        section=SettingSection.IDENTITY,
        title="OIDC Client ID",
        description="在 IdP 登记的客户端标识。",
        scope=SettingScope.TENANT,
        max_length=256,
    ),
    SettingSpec(
        key="identity.oidc_client_secret",
        section=SettingSection.IDENTITY,
        title="OIDC Client Secret",
        description="加密保存，只回显末四位；机密客户端必填。",
        scope=SettingScope.TENANT,
        secret=True,
        max_length=512,
    ),
    SettingSpec(
        key="identity.oidc_redirect_uri",
        section=SettingSection.IDENTITY,
        title="OIDC Redirect URI",
        description="本服务回调地址；必须与 IdP 登记一致。",
        scope=SettingScope.TENANT,
        max_length=2048,
    ),
    SettingSpec(
        key="identity.oidc_scopes",
        section=SettingSection.IDENTITY,
        title="OIDC Scopes",
        description="空格分隔；必须包含 openid。",
        scope=SettingScope.TENANT,
        max_length=512,
    ),
    SettingSpec(
        key="identity.oidc_groups_claim",
        section=SettingSection.IDENTITY,
        title="OIDC Groups Claim",
        description="id_token 中组声明的名称；默认 groups。",
        scope=SettingScope.TENANT,
        max_length=128,
    ),
    SettingSpec(
        key="identity.oidc_token_auth_method",
        section=SettingSection.IDENTITY,
        title="OIDC Token Auth Method",
        description="token 端点认证方式。",
        scope=SettingScope.TENANT,
        choices=("client_secret_basic", "client_secret_post", "none"),
        max_length=32,
    ),
)

#: 键 → 登记信息；键名唯一，进程启动即校验。
SETTING_SPECS: Mapping[str, SettingSpec] = {spec.key: spec for spec in _SETTINGS}


def spec_for(key: str) -> SettingSpec:
    """按名取出登记信息；未登记的键不能被写入或读取。"""

    spec = SETTING_SPECS.get((key or "").strip())
    if spec is None:
        raise InvalidRequestError("未知设置项", key=key)
    return spec


def specs_for_section(section: SettingSection | str) -> tuple[SettingSpec, ...]:
    """按分区列出设置项，保持目录里的登记顺序。"""

    try:
        wanted = SettingSection(section)
    except ValueError as exc:
        raise InvalidRequestError("未知设置分区", section=section) from exc
    return tuple(spec for spec in _SETTINGS if spec.section is wanted)


def specs_for_scope(scope: SettingScope | str) -> tuple[SettingSpec, ...]:
    """按作用域列出设置项；个人页与管理员页各自只看到自己的键。"""

    try:
        wanted = SettingScope(scope)
    except ValueError as exc:
        raise InvalidRequestError("未知设置作用域", scope=scope) from exc
    return tuple(spec for spec in _SETTINGS if spec.scope is wanted)


def require_scope(spec: SettingSpec, owner: str) -> None:
    """作用域不匹配直接拒绝：管理员项没有个人版本，个人项没有租户版本。"""

    personal = bool(owner)
    if spec.scope is SettingScope.PERSONAL and not personal:
        raise InvalidRequestError("该设置只支持个人作用域", key=spec.key)
    if spec.scope is SettingScope.TENANT and personal:
        raise InvalidRequestError("该设置只支持租户作用域", key=spec.key)


def describe_spec(spec: SettingSpec) -> dict[str, Any]:
    """给管理界面用的登记投影；不含任何取值。"""

    return {
        "key": spec.key,
        "section": spec.section.value,
        "title": spec.title,
        "description": spec.description,
        "scope": spec.scope.value,
        "kind": spec.kind.value,
        "secret": spec.secret,
        "choices": list(spec.choices),
        "min_value": spec.min_value,
        "max_value": spec.max_value,
        "max_length": spec.max_length,
    }


def _validate_catalog() -> None:
    """导入时自检：敏感项必须是文本，布尔/整数项不得声明选择集。"""

    if len(SETTING_SPECS) != len(_SETTINGS):
        raise RuntimeError("设置目录存在重复键")
    for spec in _SETTINGS:
        if spec.secret and spec.kind is not SettingKind.TEXT:
            raise RuntimeError(f"敏感设置必须是文本：{spec.key}")
        if spec.choices and spec.kind is not SettingKind.TEXT:
            raise RuntimeError(f"只有文本设置可以声明选择集：{spec.key}")
        if not spec.key.startswith(f"{spec.section.value}."):
            raise RuntimeError(f"设置键必须带分区前缀：{spec.key}")
        if (
            spec.min_value is not None
            and spec.max_value is not None
            and spec.min_value > spec.max_value
        ):
            raise RuntimeError(f"设置值边界颠倒：{spec.key}")


_validate_catalog()


__all__ = [
    "MAX_SETTABLE_CPUS",
    "MAX_SETTABLE_MEMORY_MIB",
    "RESOURCE_PROFILE_CHOICES",
    "SETTING_SPECS",
    "SettingKind",
    "SettingScope",
    "SettingSection",
    "SettingSpec",
    "describe_spec",
    "require_scope",
    "spec_for",
    "specs_for_scope",
    "specs_for_section",
]
