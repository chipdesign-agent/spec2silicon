"""模型专用 HTTP 出站：固定已校验地址，保留 TLS 主机验证。"""
from __future__ import annotations

import http.client
import ipaddress
import socket
import ssl
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

from app.errors import EndpointDeniedError, LLMUnavailableError
from app.protocols.security import system_resolver
from app.security.llm_endpoint import EndpointPolicy, _category
from app.protocols.models import NetworkClass

_DNS = ThreadPoolExecutor(max_workers=4, thread_name_prefix="model-dns")
_DNS_SLOTS = threading.BoundedSemaphore(8)


def upstream_error(status: int) -> LLMUnavailableError:
    reason = {401: "MODEL_CREDENTIAL_INVALID", 403: "MODEL_ACCESS_DENIED", 404: "MODEL_NOT_FOUND",
              402: "MODEL_UPSTREAM_QUOTA", 408: "MODEL_TIMEOUT", 429: "MODEL_UPSTREAM_LIMIT"}.get(status, "MODEL_UPSTREAM_ERROR")
    return LLMUnavailableError(f"模型端点返回 HTTP {status}", status=status, reason=reason)


def request_bytes(url: str, *, method: str, body: bytes | None, headers: Mapping[str, str],
                  policy: EndpointPolicy, timeout: float, tls: ssl.SSLContext | None = None,
                  resolver: Callable[[str], Sequence[str]] = system_resolver,
                  allow_query: bool = False, private_networks: tuple = (), approved: bool = False) -> bytes:
    parts = urlsplit(url)
    if parts.query and not allow_query:
        raise LLMUnavailableError("模型请求不允许查询参数", reason="MODEL_TARGET_DENIED")
    if body is not None and len(body) > 1024 * 1024:
        raise LLMUnavailableError("模型请求超过大小限制", reason="MODEL_REQUEST_TOO_LARGE")
    parsed = policy.check_url(url.split("?", 1)[0] if allow_query else url)
    deadline = time.monotonic() + timeout

    def remaining() -> float:
        seconds = deadline - time.monotonic()
        if seconds <= 0:
            raise TimeoutError
        return seconds

    try:
        if parsed.needs_resolution:
            if not _DNS_SLOTS.acquire(blocking=False):
                raise LLMUnavailableError("模型 DNS 请求容量已满", reason="MODEL_NETWORK_ERROR")
            task = _DNS.submit(resolver, parsed.host)
            task.add_done_callback(lambda _: _DNS_SLOTS.release())
            addresses = tuple(task.result(timeout=min(5.0, remaining())))
            if not addresses:
                raise LLMUnavailableError("模型端点域名无法解析", denial="unresolved", reason="MODEL_NETWORK_ERROR")
            policy.check_resolved(parsed.host, addresses)
        elif parsed.is_loopback_name:
            addresses = ("127.0.0.1",)
        else:
            addresses = (parsed.host,)
        for address in addresses:
            ip = ipaddress.ip_address(address)
            ip = getattr(ip, "ipv4_mapped", None) or ip
            category = _category(str(ip))
            if approved and ((category is NetworkClass.PRIVATE and not any(ip in net for net in private_networks))
                             or (category is NetworkClass.LOOPBACK and parsed.scheme == "https")):
                raise EndpointDeniedError("解析地址不属于批准模型目标")
    except EndpointDeniedError as exc:
        raise LLMUnavailableError("模型端点未通过出站安全校验", denial=exc.context.get("denial"),
                                  reason="MODEL_TARGET_DENIED") from None
    except TimeoutError:
        raise LLMUnavailableError("模型 DNS 请求超时", reason="MODEL_TIMEOUT") from None
    except (OSError, ValueError):
        raise LLMUnavailableError("模型端点域名无法解析", reason="MODEL_NETWORK_ERROR") from None

    # HTTPS 的 socket 单独登记，连接对象交出响应或 TLS 开始握手后仍可终止。
    connected: list[socket.socket] = []
    timed_out = threading.Event()

    class BoundedHTTPSConnection(http.client.HTTPSConnection):
        def connect(self) -> None:
            http.client.HTTPConnection.connect(self)
            wrapped = self._context.wrap_socket(self.sock, server_hostname=parsed.host, do_handshake_on_connect=False)
            connected.append(wrapped)
            self.sock = wrapped
            wrapped.settimeout(remaining())
            wrapped.do_handshake()

    try:
        connection = (BoundedHTTPSConnection(parsed.host, parsed.port, timeout=min(10.0, remaining()),
                                             context=tls or ssl.create_default_context())
                      if parsed.scheme == "https" else
                      http.client.HTTPConnection(parsed.host, parsed.port, timeout=min(10.0, remaining())))
        watchdog_delay = remaining()
    except TimeoutError:
        raise LLMUnavailableError("模型请求超时", reason="MODEL_TIMEOUT") from None

    def expire() -> None:
        timed_out.set()
        for sock in [connection.sock, *connected]:
            if sock is not None:
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    continue

    def dial(_address: tuple, _timeout: float, _source: tuple | None = None) -> socket.socket:
        for candidate in addresses:
            ip = ipaddress.ip_address(candidate)
            sock = socket.socket(socket.AF_INET6 if ip.version == 6 else socket.AF_INET, socket.SOCK_STREAM)
            connected.append(sock)
            try:
                sock.settimeout(min(10.0, remaining()))
                sock.connect((str(ip), parsed.port))
                sock.settimeout(remaining())
                return sock
            except OSError:
                sock.close()
        raise OSError("model connection failed")

    connection._create_connection = dial
    watchdog = threading.Timer(watchdog_delay, expire)
    watchdog.daemon = True
    response: http.client.HTTPResponse | None = None
    watchdog.start()
    try:
        path = parts.path or "/"
        if parts.query:
            path += "?" + parts.query
        connection.request(method, path, body=body, headers=dict(headers))
        response = connection.getresponse()
        if 300 <= response.status < 400:
            raise LLMUnavailableError("模型端点返回重定向：拒绝跟随", status=response.status, reason="MODEL_TARGET_DENIED")
        if response.status != 200:
            raise upstream_error(response.status)
        data = response.read(policy.max_response_bytes + 1)
        remaining()
        if len(data) > policy.max_response_bytes:
            raise LLMUnavailableError("模型响应体超过上限", limit=policy.max_response_bytes, reason="MODEL_RESPONSE_TOO_LARGE")
        return data
    except (OSError, http.client.HTTPException, ValueError) as exc:
        if timed_out.is_set() or isinstance(exc, TimeoutError):
            raise LLMUnavailableError("模型请求超时", reason="MODEL_TIMEOUT") from None
        raise LLMUnavailableError("无法连接模型端点", reason="MODEL_NETWORK_ERROR") from None
    finally:
        watchdog.cancel()
        if response is not None:
            response.close()
        connection.close()
        for sock in connected:
            sock.close()
