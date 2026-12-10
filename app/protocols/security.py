"""协议网关的安全边界（E 批）：SSRF、Schema 预算、凭据与不可信文本。

设计要点：

* 目标由审批固定，连接前**重新解析 DNS**，并支持把实际连接 IP 与解析结果
  对比以发现 DNS 重绑定；重定向必须携带次数并重新校验；
* 环回、链路本地与云元数据永远拒绝，企业私网只能以显式例外放行；
* 外部 Schema 超过 256KiB、深度超过 16 或含外部 ``$ref`` 直接拒绝，不做
  远程引用解析；
* secret 只从环境变量解引用，值不会出现在 ``repr``/日志中；外部文本一律
  包成"不可信数据"块，不作为系统指令。
"""

from __future__ import annotations

import ipaddress
import json
import os
import re
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime

from app.errors import ConfigurationError, EndpointDeniedError
from app.protocols.models import (
    MAX_SCHEMA_BYTES,
    MAX_SCHEMA_DEPTH,
    MAX_SCHEMA_NODES,
    METADATA_IPS,
    EndpointApproval,
    EndpointDecision,
    EndpointDenial,
    EndpointTarget,
    NetworkClass,
    SchemaBudgetResult,
    SchemaProblem,
    utcnow,
)

Resolver = Callable[[str], Sequence[str]]

#: 允许本地引用（``#/...`` 或 ``#anchor``），其余一律视为外部引用。
REF_KEYS = ("$ref", "$dynamicRef", "$recursiveRef")

#: secret 只允许这些字符；对应环境变量名前缀。
SECRET_ENV_PREFIX = "CDA_SECRET_"
SECRET_REF_PATTERN = re.compile(r"^[a-z][a-z0-9_.-]{0,63}$")

#: 不可信文本保留上限（字符）。
UNTRUSTED_LIMIT = 4096
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

_CLASS_SEVERITY: dict[NetworkClass, int] = {
    NetworkClass.PUBLIC: 0,
    NetworkClass.PRIVATE: 1,
    NetworkClass.RESERVED: 2,
    NetworkClass.LINK_LOCAL: 3,
    NetworkClass.LOOPBACK: 4,
    NetworkClass.METADATA: 5,
}


# --------------------------------------------------------------------------- IP 分类


def _normalize_ip(value: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    parsed = ipaddress.ip_address(value.strip())
    mapped = getattr(parsed, "ipv4_mapped", None)
    if mapped is not None:
        return mapped
    return parsed


def classify_ip(value: str) -> NetworkClass:
    """把 IP 归入安全类别；无法解析的输入按 ``ValueError`` 上抛。"""

    address = _normalize_ip(value)
    if str(address) in METADATA_IPS:
        return NetworkClass.METADATA
    if address.is_loopback:
        return NetworkClass.LOOPBACK
    if address.is_link_local:
        return NetworkClass.LINK_LOCAL
    if address.is_private:
        return NetworkClass.PRIVATE
    if address.is_global:
        return NetworkClass.PUBLIC
    return NetworkClass.RESERVED


def classify_host(host: str) -> NetworkClass | None:
    """字面量 IP 返回类别；域名返回 ``None``（需要 DNS 解析）。"""

    try:
        return classify_ip(host)
    except ValueError:
        return None


def system_resolver(host: str) -> tuple[str, ...]:
    """部署默认解析器；单元测试必须注入替身，避免真实网络。"""

    import socket

    infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    return tuple(sorted({str(item[4][0]) for item in infos}))


# --------------------------------------------------------------------------- SSRF 守卫


class EndpointGuard:
    """按审批结果校验目标；不修改审批，也不发起 HTTP 请求。"""

    def __init__(self, resolver: Resolver | None = None) -> None:
        self._resolver: Resolver = resolver or system_resolver

    # ------------------------------------------------------------------ 解析

    def resolve(self, host: str) -> tuple[str, ...]:
        literal = classify_host(host)
        if literal is not None:
            return (host,)
        try:
            raw = self._resolver(host)
        except OSError:
            return ()
        addresses: list[str] = []
        for item in raw:
            try:
                normalized = str(_normalize_ip(item))
            except ValueError:
                # 解析器给出非法地址：按不可解析处理，fail closed。
                return ()
            if normalized not in addresses:
                addresses.append(normalized)
        return tuple(addresses)

    # ------------------------------------------------------------------ 校验

    def check(
        self,
        approval: EndpointApproval,
        target: EndpointTarget | None = None,
        *,
        now: datetime | None = None,
        redirect_count: int = 0,
        connected_ip: str | None = None,
        pinned_ips: Sequence[str] | None = None,
    ) -> EndpointDecision:
        moment = now or utcnow()
        planned = target or approval.target

        if not approval.active(now=moment):
            return _deny(
                EndpointDenial.STATE, planned, "端点未批准、已撤销或已过期"
            )
        if redirect_count > approval.max_redirects:
            return _deny(
                EndpointDenial.TOO_MANY_REDIRECTS,
                planned,
                f"重定向次数超过批准上限 {approval.max_redirects}",
            )
        if planned.scheme == "http" and not approval.allow_plain_http:
            return _deny(
                EndpointDenial.PLAIN_HTTP_FORBIDDEN, planned, "默认要求 TLS"
            )
        allowed_hosts = approval.host_allowlist or (approval.target.host,)
        if planned.host not in allowed_hosts:
            return _deny(
                EndpointDenial.HOST_NOT_APPROVED, planned, "目标主机不在批准清单"
            )
        if planned.effective_port != approval.target.effective_port:
            return _deny(
                EndpointDenial.PORT_NOT_APPROVED,
                planned,
                f"目标端口必须固定为 {approval.target.effective_port}",
            )

        resolved = self.resolve(planned.host)
        if not resolved:
            return _deny(EndpointDenial.UNRESOLVED, planned, "目标无法解析")

        worst: NetworkClass | None = None
        for address in resolved:
            category = classify_ip(address)
            if worst is None or _CLASS_SEVERITY[category] > _CLASS_SEVERITY[worst]:
                worst = category
            denial = _denial_for(category, approval)
            if denial is not None:
                return _deny(
                    denial,
                    planned,
                    f"{address} 属于 {category.value}",
                    resolved=resolved,
                    host_class=category,
                )

        if connected_ip is not None:
            try:
                normalized = str(_normalize_ip(connected_ip))
            except ValueError:
                return _deny(
                    EndpointDenial.REBINDING,
                    planned,
                    "实际连接地址非法",
                    resolved=resolved,
                    host_class=worst,
                )
            if normalized not in resolved:
                return _deny(
                    EndpointDenial.REBINDING,
                    planned,
                    "实际连接地址与解析结果不一致（DNS 重绑定）",
                    resolved=resolved,
                    host_class=worst,
                )

        if pinned_ips is not None:
            expected = {str(_normalize_ip(item)) for item in pinned_ips}
            if expected != set(resolved):
                return _deny(
                    EndpointDenial.REBINDING,
                    planned,
                    "重定向后解析结果发生变化",
                    resolved=resolved,
                    host_class=worst,
                )

        return EndpointDecision(
            allowed=True,
            target_uri=planned.uri,
            resolved_ips=resolved,
            host_class=worst,
        )

    def require(
        self,
        approval: EndpointApproval,
        target: EndpointTarget | None = None,
        **kwargs: object,
    ) -> EndpointDecision:
        """校验失败直接抛 :class:`EndpointDeniedError`（API 403）。"""

        decision = self.check(approval, target, **kwargs)  # type: ignore[arg-type]
        if not decision.allowed:
            raise EndpointDeniedError(
                "外部端点未通过安全校验",
                endpoint_id=approval.endpoint_id,
                denial=decision.denial.value if decision.denial else "denied",
                detail=decision.detail,
            )
        return decision


def _denial_for(category: NetworkClass, approval: EndpointApproval) -> EndpointDenial | None:
    if category is NetworkClass.PUBLIC:
        return None
    if category is NetworkClass.PRIVATE:
        return None if approval.allow_private else EndpointDenial.PRIVATE_NOT_APPROVED
    if category is NetworkClass.LOOPBACK:
        # 管理员已显式批准私网（含回环）例外时放行；否则 loopback 一律拒绝。
        return None if approval.allow_private else EndpointDenial.LOOPBACK
    if category is NetworkClass.LINK_LOCAL:
        return EndpointDenial.LINK_LOCAL
    if category is NetworkClass.METADATA:
        return EndpointDenial.METADATA
    return EndpointDenial.RESERVED


def _deny(
    denial: EndpointDenial,
    target: EndpointTarget,
    detail: str,
    *,
    resolved: Sequence[str] = (),
    host_class: NetworkClass | None = None,
) -> EndpointDecision:
    return EndpointDecision(
        allowed=False,
        denial=denial,
        target_uri=target.uri,
        resolved_ips=tuple(resolved),
        host_class=host_class,
        detail=detail[:300],
    )


# --------------------------------------------------------------------------- Schema 预算


def validate_external_schema(
    raw: bytes | str,
    *,
    limit_bytes: int = MAX_SCHEMA_BYTES,
    max_depth: int = MAX_SCHEMA_DEPTH,
) -> SchemaBudgetResult:
    """校验外部 Schema 的大小/深度/节点数，并拒绝任何外部 ``$ref``。"""

    payload = raw.encode("utf-8") if isinstance(raw, str) else raw
    size = len(payload)
    if size > limit_bytes:
        return SchemaBudgetResult(
            ok=False,
            size_bytes=size,
            max_depth=0,
            nodes=0,
            problems=(SchemaProblem.TOO_LARGE,),
        )
    try:
        document = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return SchemaBudgetResult(
            ok=False,
            size_bytes=size,
            max_depth=0,
            nodes=0,
            problems=(SchemaProblem.INVALID_JSON,),
        )

    problems: list[SchemaProblem] = []
    deepest = 0
    nodes = 0
    stack: list[tuple[object, int]] = [(document, 1)]
    while stack:
        node, level = stack.pop()
        nodes += 1
        deepest = max(deepest, level)
        if nodes > MAX_SCHEMA_NODES:
            problems.append(SchemaProblem.TOO_MANY_NODES)
            break
        if level > max_depth:
            problems.append(SchemaProblem.TOO_DEEP)
            continue
        if isinstance(node, dict):
            for key, value in node.items():
                if key in REF_KEYS:
                    problem = _ref_problem(value)
                    if problem is not None:
                        problems.append(problem)
                stack.append((value, level + 1))
        elif isinstance(node, list):
            for item in node:
                stack.append((item, level + 1))

    unique = tuple(dict.fromkeys(problems))
    return SchemaBudgetResult(
        ok=not unique,
        size_bytes=size,
        max_depth=deepest,
        nodes=nodes,
        problems=unique,
    )


def _ref_problem(value: object) -> SchemaProblem | None:
    if not isinstance(value, str):
        return SchemaProblem.UNSUPPORTED_REF
    if value.startswith("#"):
        return None
    return SchemaProblem.EXTERNAL_REF


# --------------------------------------------------------------------------- 凭据


class SecretValue:
    """凭据包装：只有显式 ``reveal()`` 才拿得到明文，日志里永远是 ``***``。"""

    __slots__ = ("_value",)

    def __init__(self, value: str) -> None:
        if not value:
            raise ConfigurationError("secret 值为空")
        self._value = value

    def reveal(self) -> str:
        return self._value

    def __repr__(self) -> str:
        return "SecretValue(***)"

    __str__ = __repr__

    def __eq__(self, other: object) -> bool:
        return isinstance(other, SecretValue) and other._value == self._value

    def __hash__(self) -> int:
        return hash(self._value)


class EnvSecretResolver:
    """把 ``secret_ref`` 映射到 ``CDA_SECRET_*`` 环境变量；不落盘、不回显。"""

    def __init__(
        self,
        environ: Mapping[str, str] | None = None,
        *,
        prefix: str = SECRET_ENV_PREFIX,
    ) -> None:
        self._environ = os.environ if environ is None else environ
        self._prefix = prefix

    def env_name(self, secret_ref: str) -> str:
        if not SECRET_REF_PATTERN.match(secret_ref):
            raise ConfigurationError("secret_ref 非法", secret_ref=secret_ref)
        token = re.sub(r"[^A-Z0-9]+", "_", secret_ref.upper())
        return f"{self._prefix}{token}"

    def resolve(self, secret_ref: str) -> SecretValue:
        name = self.env_name(secret_ref)
        value = self._environ.get(name, "")
        if not value:
            raise ConfigurationError(
                "secret 未配置", secret_ref=secret_ref, env=name
            )
        return SecretValue(value)


# --------------------------------------------------------------------------- 不可信文本


def quote_untrusted(text: str, *, limit: int = UNTRUSTED_LIMIT) -> str:
    """把外部描述/日志包成数据块，去掉控制字符并限制长度。"""

    cleaned = _CONTROL_CHARS.sub("", text.replace("\r\n", "\n").replace("\r", "\n"))
    if len(cleaned) > limit:
        removed = len(cleaned) - limit
        cleaned = cleaned[:limit] + f"\n[truncated {removed} chars]"
    return f"[BEGIN UNTRUSTED DATA]\n{cleaned}\n[END UNTRUSTED DATA]"


def redact_secret(text: str, secret: SecretValue | None) -> str:
    if secret is None:
        return text
    value = secret.reveal()
    if not value:
        return text
    return text.replace(value, "***")


__all__ = [
    "REF_KEYS",
    "SECRET_ENV_PREFIX",
    "SECRET_REF_PATTERN",
    "UNTRUSTED_LIMIT",
    "EndpointGuard",
    "EnvSecretResolver",
    "Resolver",
    "SecretValue",
    "classify_host",
    "classify_ip",
    "quote_untrusted",
    "redact_secret",
    "system_resolver",
    "validate_external_schema",
]
