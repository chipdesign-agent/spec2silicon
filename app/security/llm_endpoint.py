"""LLM 出站端点的安全策略（阶段 7）。

为什么单独一层：端点地址来自设置页与企业库，属于“可被改动的服务端配置”。
只校验 scheme 不够——攻击者可以把地址指向云元数据、内网服务或先跳到别处：

* 远端必须 https；明文 http 只允许回环（本机桩 / 本地推理服务）；
* 云元数据、链路本地、保留地址**永远拒绝**；私网默认拒绝，
  只有 ``LLM_ALLOW_PRIVATE_ENDPOINTS=1`` 才放行（自建模型服务），
  且放行私网也不会放行元数据；
* ``LLM_ALLOWED_HOSTS`` 非空时只允许列出的主机（大小写不敏感，含端口写法需写主机名）；
* 域名在**发请求前**解析：任一解析结果落入拒绝类别即失败，避免
  “域名看起来正常、解析到 169.254.169.254”。字面量 IP 与 localhost 不查 DNS；
* 响应体读取上限 ``LLM_MAX_RESPONSE_BYTES``：超限失败，不静默截断后当成功。

与 :mod:`app.protocols.security` 的分工：那边按“已审批端点”做完整审批/重定向计数，
这里只服务模型调用这一条固定形状的路径，因此复用同一套 IP 分类，不重复实现。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from urllib.parse import urlparse

from app.errors import ConfigurationError, EndpointDeniedError
from app.protocols.models import METADATA_IPS, NetworkClass
from app.protocols.security import classify_host, classify_ip

#: 允许私网端点（自建模型服务）的显式开关；默认关闭。
ENV_ALLOW_PRIVATE = "LLM_ALLOW_PRIVATE_ENDPOINTS"
#: 主机白名单（逗号分隔）；为空表示不按主机名限制。
ENV_ALLOWED_HOSTS = "LLM_ALLOWED_HOSTS"
#: 单次响应体读取上限（字节）。
ENV_MAX_RESPONSE_BYTES = "LLM_MAX_RESPONSE_BYTES"

DEFAULT_MAX_RESPONSE_BYTES = 4 * 1024 * 1024
MAX_ALLOWED_HOSTS = 16
#: 允许 http（明文）的名字：与字面量回环地址同义。
LOOPBACK_NAMES = frozenset(
    {"localhost", "localhost.localdomain", "ip6-localhost", "ip6-loopback"}
)
_TRUTHY = frozenset({"1", "true", "yes", "on"})
_FALSY = frozenset({"0", "false", "no", "off"})
_DENIED_CLASSES = frozenset(
    {NetworkClass.METADATA, NetworkClass.LINK_LOCAL, NetworkClass.RESERVED}
)


@dataclass(frozen=True)
class ParsedEndpoint:
    """一次 URL 解析的结构化结果；``uri`` 已去掉 query/fragment。"""

    scheme: str
    host: str
    port: int
    uri: str
    is_loopback_name: bool = False

    @property
    def needs_resolution(self) -> bool:
        """只有域名需要发请求前解析；字面量 IP 与 localhost 不查 DNS。"""

        return not self.is_loopback_name and classify_host(self.host) is None


@dataclass(frozen=True)
class EndpointPolicy:
    """模型端点的出站策略；不可变，随 Endpoint 一起装配。"""

    allow_private: bool = False
    allowed_hosts: tuple[str, ...] = ()
    max_response_bytes: int = DEFAULT_MAX_RESPONSE_BYTES

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> EndpointPolicy:
        """解析环境变量；非法值直接报错，不悄悄退回更宽松的默认值。"""

        allow_private = _flag(
            env.get(ENV_ALLOW_PRIVATE) or "", default=False, name=ENV_ALLOW_PRIVATE
        )
        raw_hosts = (env.get(ENV_ALLOWED_HOSTS) or "").strip()
        hosts = tuple(
            dict.fromkeys(item.strip().lower() for item in raw_hosts.split(",") if item.strip())
        )
        if len(hosts) > MAX_ALLOWED_HOSTS:
            raise ConfigurationError(
                f"{ENV_ALLOWED_HOSTS} 最多 {MAX_ALLOWED_HOSTS} 项", count=len(hosts)
            )
        return cls(
            allow_private=allow_private,
            allowed_hosts=hosts,
            max_response_bytes=_limit(env.get(ENV_MAX_RESPONSE_BYTES) or ""),
        )

    # ------------------------------------------------------------------ 校验

    def check_url(self, url: str) -> ParsedEndpoint:
        """校验 URL 的形状与主机类别；失败抛 :class:`EndpointDeniedError`。"""

        if not url or any(ord(char) <= 32 or ord(char) == 127 for char in url) or "\\" in url or "?" in url or "#" in url:
            _deny("url_shape", "模型端点不得含控制字符、查询或片段")
        try:
            parsed = urlparse(url)
            explicit_port = parsed.port
        except ValueError:
            _deny("url_shape", "模型端点格式非法")
        if parsed.scheme not in {"http", "https"}:
            _deny("scheme", "LLM_BASE_URL 必须是 http(s) URL", url=url)
        if parsed.username is not None or parsed.password is not None:
            _deny(
                "userinfo",
                "端点地址不得包含用户名或密码（凭据只走 Authorization 头）",
                host=parsed.hostname or "",
            )
        host = (parsed.hostname or "").strip().lower().rstrip(".")
        if not host:
            _deny("host", "端点地址缺少主机名", url=url)
        if self.allowed_hosts and host not in self.allowed_hosts:
            _deny(
                "host_not_allowed",
                f"端点主机不在 {ENV_ALLOWED_HOSTS} 白名单内",
                host=host,
            )
        if explicit_port == 0:
            _deny("port", "模型端点端口非法")
        port = explicit_port or (443 if parsed.scheme == "https" else 80)
        loopback_name = host in LOOPBACK_NAMES
        if loopback_name:
            category: NetworkClass | None = NetworkClass.LOOPBACK
        else:
            try:
                category = _category(host)
            except ValueError:
                category = None  # 域名：发请求前再解析
        if category is not None:
            self._require_category(category, host=host)
        if parsed.scheme == "http" and category is not NetworkClass.LOOPBACK:
            _deny(
                "plain_http",
                "明文 HTTP 只允许回环地址：远端端点必须用 https，否则 API Key 会明文上网",
                host=host,
            )
        return ParsedEndpoint(
            scheme=parsed.scheme,
            host=host,
            port=port,
            uri=f"{parsed.scheme}://{host}:{port}",
            is_loopback_name=loopback_name,
        )

    def check_resolved(self, host: str, addresses: Sequence[str]) -> None:
        """域名解析结果校验：任一地址被拒绝则整次调用失败。"""

        if not addresses:
            _deny("unresolved", "模型端点域名无法解析（拒绝在未知地址上发请求）", host=host)
        for address in addresses:
            normalized = str(address).strip()
            try:
                category = _category(normalized)
            except ValueError:
                _deny("reserved", "解析结果不是合法 IP", host=host, address=normalized)
            if category is NetworkClass.LOOPBACK:
                _deny(
                    "rebinding",
                    "域名解析到回环地址，疑似 DNS 重绑定",
                    host=host,
                    address=normalized,
                )
            self._require_category(category, host=host, address=normalized)

    def _require_category(
        self, category: NetworkClass, *, host: str, address: str | None = None
    ) -> None:
        if category in _DENIED_CLASSES:
            _deny(
                category.value,
                f"端点地址属于 {category.value} 网段，任何配置都不放行",
                host=host,
                address=address,
            )
        if category is NetworkClass.PRIVATE and not self.allow_private:
            _deny(
                "private",
                f"端点指向私网地址；如确为自建模型服务，请显式设置 {ENV_ALLOW_PRIVATE}=1",
                host=host,
                address=address,
            )


def _category(value: str) -> NetworkClass:
    """在共享分类之上补两条：未指定地址与组播永远按保留处理。

    ``ipaddress`` 把 0.0.0.0 归为私网、把 224.0.0.0/4 归为公网，两者都不适合
    作为模型端点；直接在这里改判，避免“显式允许私网”顺带放行 0.0.0.0。
    """

    import ipaddress

    address = ipaddress.ip_address(value.strip())
    mapped = getattr(address, "ipv4_mapped", None)
    if mapped is not None:
        address = mapped
    if str(address) in METADATA_IPS:
        return NetworkClass.METADATA
    if address.is_unspecified or address.is_multicast or address.is_reserved:
        return NetworkClass.RESERVED
    return classify_ip(str(address))


def _deny(denial: str, message: str, **context: object) -> None:
    raise EndpointDeniedError(message, denial=denial, **context)


def _flag(raw: str, *, default: bool, name: str) -> bool:
    text = (raw or "").strip().lower()
    if not text:
        return default
    if text in _TRUTHY:
        return True
    if text in _FALSY:
        return False
    raise ConfigurationError(f"{name} 只接受 1/0、true/false、yes/no、on/off", value=raw)


def _limit(raw: str) -> int:
    text = (raw or "").strip()
    if not text:
        return DEFAULT_MAX_RESPONSE_BYTES
    try:
        value = int(text)
    except ValueError as exc:
        raise ConfigurationError(f"{ENV_MAX_RESPONSE_BYTES} 必须是正整数", value=raw) from exc
    if value < 1024:
        raise ConfigurationError(
            f"{ENV_MAX_RESPONSE_BYTES} 不能小于 1024 字节（否则正常响应也会被拒）",
            value=value,
        )
    return value


__all__ = [
    "DEFAULT_MAX_RESPONSE_BYTES",
    "ENV_ALLOWED_HOSTS",
    "ENV_ALLOW_PRIVATE",
    "ENV_MAX_RESPONSE_BYTES",
    "EndpointPolicy",
    "LOOPBACK_NAMES",
    "MAX_ALLOWED_HOSTS",
    "ParsedEndpoint",
]
