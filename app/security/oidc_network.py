"""OIDC 专用出站网络边界：地址固定、TLS 主机校验、不跟随重定向。"""

from __future__ import annotations

import hashlib
import http.client
import ipaddress
import json
import os
import socket
import ssl
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import urlencode, urlsplit

from app.errors import AuthenticationError, ConfigurationError
from app.protocols.models import METADATA_IPS, NetworkClass
from app.protocols.security import classify_ip


class OidcNetwork:
    def __init__(self, env: Mapping[str, str] | None = None) -> None:
        source = os.environ if env is None else env
        self.allowed = frozenset(item.strip().lower() for item in source.get("CDA_OIDC_ALLOWED_HOSTS", "").split(",") if item.strip())
        self.cidrs = tuple(ipaddress.ip_network(item.strip()) for item in source.get("CDA_OIDC_ALLOWED_CIDRS", "").split(",") if item.strip())
        self.development = source.get("CDA_AUTH_MODE") in {"none", "local_token"}
        self.algorithms = tuple(source.get("CDA_OIDC_ALLOWED_ALGORITHMS", "RS256 PS256 ES256").split())
        if not self.algorithms or not set(self.algorithms) <= {"RS256", "PS256", "ES256"}:
            raise ConfigurationError("OIDC 签名算法部署白名单非法")
        ca = source.get("CDA_OIDC_CA_BUNDLE") or None
        self.context = ssl.create_default_context(cafile=ca)
        self.fingerprint = hashlib.sha256(json.dumps({"hosts": sorted(self.allowed), "cidrs": [str(n) for n in self.cidrs],
                                                      "ca": hashlib.sha256(Path(ca).read_bytes()).hexdigest() if ca else "system",
                                                      "development": self.development, "algorithms": self.algorithms}, sort_keys=True).encode()).hexdigest()
        if source.get("CDA_OIDC_HTTP_PROXY"):
            raise ConfigurationError("OIDC 显式代理暂不支持；请使用部署网络出口")

    def addresses(self, url: str) -> tuple[str, list[tuple[int, tuple]]]:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
        if not host or parts.username or parts.password or parts.fragment or parts.scheme not in {"http", "https"}:
            raise AuthenticationError("OIDC URL 形状非法")
        port = parts.port or (443 if parts.scheme == "https" else 80)
        if not self.development and not self.allowed:
            raise AuthenticationError("企业 OIDC 需要部署主机及端口白名单")
        if self.allowed and f"{host}:{port}" not in self.allowed and not (host in self.allowed and (port == 443 or self.development)):
            raise AuthenticationError("OIDC 主机或端口不在部署白名单")
        if parts.scheme != "https" and not (self.development and host in {"127.0.0.1", "localhost", "::1"}):
            raise AuthenticationError("企业 OIDC 必须使用 HTTPS")
        try:
            resolved = socket.getaddrinfo(host, parts.port or (443 if parts.scheme == "https" else 80), type=socket.SOCK_STREAM)
        except OSError as exc:
            raise AuthenticationError("OIDC DNS 解析失败") from exc
        result = []
        for family, _type, _protocol, _name, address in resolved:
            ip = ipaddress.ip_address(address[0])
            ip = getattr(ip, "ipv4_mapped", None) or ip
            category = classify_ip(str(ip))
            if category in {NetworkClass.METADATA, NetworkClass.LINK_LOCAL, NetworkClass.RESERVED} or ip.is_multicast or ip.is_unspecified or str(ip) in METADATA_IPS:
                raise AuthenticationError("OIDC DNS 指向禁止网段")
            if ip.is_loopback and not self.development:
                raise AuthenticationError("企业 OIDC 不允许回环目标")
            if ip.is_private and not (ip.is_loopback and self.development) and not any(ip in net for net in self.cidrs):
                raise AuthenticationError("OIDC 私网必须通过部署 CIDR 显式登记")
            result.append((family, address))
        if not result:
            raise AuthenticationError("OIDC DNS 没有可用地址")
        return host, result

    def get_json(self, url: str, *, timeout: float) -> dict:
        return self._request(url, None, {}, timeout)

    def post_form(self, url: str, form: Mapping[str, str], *, headers: Mapping[str, str], timeout: float) -> dict:
        return self._request(url, urlencode(form).encode(), {"Content-Type": "application/x-www-form-urlencoded", **headers}, timeout)

    def _request(self, url: str, body: bytes | None, headers: Mapping[str, str], timeout: float) -> dict:
        host, addresses = self.addresses(url)
        parts = urlsplit(url)
        family, address = addresses[0]
        connection = (http.client.HTTPSConnection(host, parts.port or 443, timeout=min(timeout, 10), context=self.context)
                      if parts.scheme == "https" else http.client.HTTPConnection(host, parts.port or 80, timeout=min(timeout, 10)))

        def connect(_address, duration, source_address=None):
            sock = socket.socket(family, socket.SOCK_STREAM)
            sock.settimeout(duration)
            try:
                sock.connect(address)
                return sock
            except BaseException:
                sock.close()
                raise

        # 固定已检查的地址；HTTPSConnection 仍以原 host 进行 SNI 与 hostname 验证。
        connection._create_connection = connect
        try:
            path = parts.path or "/"
            if parts.query:
                path += "?" + parts.query
            connection.request("POST" if body is not None else "GET", path, body=body, headers=dict(headers))
            response = connection.getresponse()
            if response.status != 200:
                raise AuthenticationError("OIDC 端点拒绝请求或返回重定向", status=response.status)
            raw = response.read(1024 * 1024 + 1)
            if len(raw) > 1024 * 1024:
                raise AuthenticationError("OIDC 响应超出大小上限")
            value = json.loads(raw)
            if not isinstance(value, dict):
                raise AuthenticationError("OIDC 响应不是 JSON 对象")
            return value
        except (OSError, ValueError, http.client.HTTPException) as exc:
            raise AuthenticationError("OIDC 网络或证书验证失败") from exc
        finally:
            connection.close()
