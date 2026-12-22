"""MCP Streamable HTTP adapter for the normalized remote EDA contract.

This adapter deliberately invokes only the seven registered ChipDesign EDA
tools. It does not infer a shell command or map arbitrary vendor tools to a
simulation action. Vendor MCP servers with a different tool schema need an
explicit, reviewed adapter.
"""

from __future__ import annotations

import json
import time
from collections.abc import Mapping
from typing import Any

from app.protocols.gateway import Transport, TransportResponse

MCP_PROTOCOL_VERSION = "2025-11-25"
MCP_COMPATIBLE_VERSIONS = frozenset({"2025-11-25", "2025-06-18", "2025-03-26"})
MCP_CLIENT_INFO = {"name": "ChipDesign Agent", "version": "0.3.0"}
MCP_TOOL_PREFIX = "chipdesign_eda_"
MCP_ACTIONS = frozenset({"discover", "submit", "query", "cancel", "logs", "collect", "reconcile"})
MCP_MAX_TOOL_PAGES = 8
MCP_MAX_TOOL_COUNT = 512


class McpStreamableHttpTransport:
    """Translate one normalized EDA action into MCP JSON-RPC over HTTP POST."""

    def __init__(self, inner: Transport, *, clock=time.monotonic) -> None:
        self._inner = inner
        self._clock = clock

    def call(
        self,
        *,
        uri: str,
        headers: Mapping[str, str],
        timeout_s: float,
        body: bytes = b"",
    ) -> TransportResponse:
        operation = next((str(value) for key, value in headers.items()
                          if str(key).lower() == "x-cda-operation"), "")
        if operation not in MCP_ACTIONS:
            return _unsupported("MCP EDA action is not in the approved operation set")
        try:
            arguments = _decode_request(body)
        except (UnicodeDecodeError, ValueError):
            return _unsupported("MCP EDA request body is not a JSON object")

        deadline = self._clock() + timeout_s
        wire_headers = {
            str(key): str(value) for key, value in headers.items()
            if str(key).lower() not in {
                "x-cda-operation", "accept", "content-type", "mcp-protocol-version",
                "mcp-session-id",
            }
        }
        wire_headers["Accept"] = "application/json, text/event-stream"
        wire_headers["Content-Type"] = "application/json"

        initialized = self._initialize(uri, wire_headers, deadline)
        if isinstance(initialized, TransportResponse):
            return initialized
        session_headers, version = initialized

        notification = self._post(
            uri, session_headers, deadline, method="notifications/initialized",
            request_id=None, params=None, version=version,
        )
        if notification.status not in {200, 202, 204}:
            return _safe_http_error(notification, "MCP initialization notification failed")

        tool_name = f"{MCP_TOOL_PREFIX}{operation}"
        tools = self._list_tools(uri, session_headers, deadline, version)
        if isinstance(tools, TransportResponse):
            return tools
        tool_schema = tools.get(tool_name)
        if tool_schema is None:
            return _unsupported(f"MCP server does not expose the required tool: {tool_name}")
        if not _accepts_normalized_request(tool_schema):
            return _unsupported(
                f"MCP tool has an incompatible input schema: {tool_name}; "
                "expected a required object argument named 'request'"
            )

        response = self._post(
            uri, session_headers, deadline, method="tools/call", request_id=3,
            params={"name": tool_name, "arguments": {"request": arguments}},
            version=version,
        )
        return _normalize_tool_response(response, request_id=3, operation=operation)

    def _initialize(
        self, uri: str, headers: Mapping[str, str], deadline: float,
    ) -> tuple[dict[str, str], str] | TransportResponse:
        response = self._post(
            uri, headers, deadline, method="initialize", request_id=1,
            params={
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": MCP_CLIENT_INFO,
            },
            version=None,
        )
        if response.status >= 300:
            return _safe_http_error(response, "MCP initialize request failed")
        rpc = _decode_rpc(response)
        result = None if rpc is None else rpc.get("result")
        if (rpc is None or rpc.get("id") != 1 or not isinstance(result, dict)
                or not isinstance(result.get("protocolVersion"), str)):
            return _unsupported("MCP initialize returned an invalid JSON-RPC result")
        version = result["protocolVersion"]
        if version not in MCP_COMPATIBLE_VERSIONS:
            return _unsupported("MCP server selected an unsupported protocol version")
        capabilities = result.get("capabilities")
        if not isinstance(capabilities, dict) or not isinstance(capabilities.get("tools"), dict):
            return _unsupported("MCP server did not advertise tool support")

        session_headers = dict(headers)
        session_id = response.headers.get("mcp-session-id")
        if session_id:
            if not _valid_session_id(session_id):
                return _unsupported("MCP server returned an invalid session identifier")
            session_headers["MCP-Session-Id"] = session_id
        session_headers["MCP-Protocol-Version"] = version
        return session_headers, version

    def _list_tools(
        self,
        uri: str,
        headers: Mapping[str, str],
        deadline: float,
        version: str,
    ) -> dict[str, dict[str, Any]] | TransportResponse:
        tools: dict[str, dict[str, Any]] = {}
        cursor: str | None = None
        for page in range(MCP_MAX_TOOL_PAGES):
            params: dict[str, Any] = {} if cursor is None else {"cursor": cursor}
            request_id = 10 + page
            response = self._post(
                uri, headers, deadline, method="tools/list", request_id=request_id,
                params=params, version=version,
            )
            if response.status >= 300:
                return _safe_http_error(response, "MCP tools/list request failed")
            rpc = _decode_rpc(response)
            if rpc is None or rpc.get("id") != request_id or not isinstance(rpc.get("result"), dict):
                return _unsupported("MCP tools/list returned an invalid JSON-RPC result")
            result = rpc["result"]
            entries = result.get("tools")
            if not isinstance(entries, list):
                return _unsupported("MCP tools/list did not include a tool array")
            for entry in entries:
                if not isinstance(entry, dict) or not isinstance(entry.get("name"), str):
                    continue
                name = entry["name"]
                schema = entry.get("inputSchema")
                if not isinstance(schema, dict):
                    # Keep the tool visible but make it fail the normalized
                    # request contract check if it is selected below.
                    schema = {}
                previous = tools.get(name)
                if previous is not None and previous != schema:
                    return _unsupported("MCP tools/list returned conflicting duplicate tool definitions")
                tools[name] = schema
                if len(tools) > MCP_MAX_TOOL_COUNT:
                    return _unsupported("MCP tool catalogue exceeds the discovery limit")
            next_cursor = result.get("nextCursor")
            if next_cursor is None:
                return tools
            if not isinstance(next_cursor, str) or not next_cursor or len(next_cursor) > 512:
                return _unsupported("MCP tools/list returned an invalid pagination cursor")
            cursor = next_cursor
        return _unsupported("MCP tool catalogue exceeds the pagination limit")

    def _post(
        self,
        uri: str,
        headers: Mapping[str, str],
        deadline: float,
        *,
        method: str,
        request_id: int | None,
        params: dict[str, Any] | None,
        version: str | None,
    ) -> TransportResponse:
        remaining = deadline - self._clock()
        if remaining <= 0:
            raise TimeoutError("MCP operation exceeded its request budget")
        message: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if request_id is not None:
            message["id"] = request_id
        if params is not None:
            message["params"] = params
        request_headers = dict(headers)
        if version is not None:
            request_headers["MCP-Protocol-Version"] = version
        body = json.dumps(message, ensure_ascii=False, sort_keys=True,
                          separators=(",", ":")).encode("utf-8")
        return self._inner.call(uri=uri, headers=request_headers,
                                timeout_s=remaining, body=body)


def _decode_request(body: bytes) -> dict[str, Any]:
    if not body:
        return {}
    value = json.loads(body.decode("utf-8"))
    if not isinstance(value, dict):
        raise ValueError("request must be a JSON object")
    return value


def _decode_rpc(response: TransportResponse) -> dict[str, Any] | None:
    raw = response.body
    if response.content_type.lower().startswith("text/event-stream"):
        data: list[bytes] = []
        frames: list[bytes] = []
        for line in raw.splitlines():
            if line.startswith(b"data:"):
                data.append(line[5:].lstrip())
            elif not line.strip() and data:
                frames.append(b"\n".join(data))
                data = []
        if data:
            frames.append(b"\n".join(data))
        for frame in reversed(frames):
            candidate = _json_object(frame)
            if candidate is not None and ("result" in candidate or "error" in candidate):
                return candidate
        return None
    return _json_object(raw)


def _json_object(raw: bytes) -> dict[str, Any] | None:
    try:
        value = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def _normalize_tool_response(
    response: TransportResponse, *, request_id: int, operation: str,
) -> TransportResponse:
    if response.status >= 300:
        return _safe_http_error(response, "MCP tools/call request failed")
    rpc = _decode_rpc(response)
    if rpc is None or rpc.get("id") != request_id:
        return _unsupported("MCP tools/call returned an invalid JSON-RPC response")
    if "error" in rpc:
        return TransportResponse(status=502, body=b'{"error":"MCP tool call failed"}',
                                 content_type="application/json")
    result = rpc.get("result")
    if not isinstance(result, dict):
        return _unsupported("MCP tools/call returned an invalid tool result")
    if result.get("isError") is True:
        return TransportResponse(status=502, body=b'{"error":"MCP tool call failed"}',
                                 content_type="application/json")
    structured = result.get("structuredContent")
    if isinstance(structured, dict):
        return _json_response(structured)
    content = result.get("content")
    texts = [str(item.get("text", "")) for item in content
             if isinstance(item, dict) and item.get("type") == "text"] if isinstance(content, list) else []
    if len(texts) == 1:
        try:
            decoded = json.loads(texts[0])
        except ValueError:
            decoded = {"text": texts[0]} if operation == "logs" else None
        if isinstance(decoded, dict):
            return _json_response(decoded)
    if operation == "logs" and texts:
        return _json_response({"text": "\n".join(texts)})
    return _unsupported("MCP tool result did not contain the required structured payload")


def _valid_session_id(value: str) -> bool:
    return 0 < len(value) <= 256 and all(0x21 <= ord(char) <= 0x7E for char in value)


def _accepts_normalized_request(input_schema: Mapping[str, Any]) -> bool:
    """Require the MCP tool's declared input to match our single-argument envelope.

    The adapter intentionally sends ``{"request": <normalized payload>}``.
    Checking the declaration during discovery catches a common configuration
    error before a provider can be treated as callable. Vendor-native schemas
    still require an explicit mapping adapter; this check never guesses one.
    """

    if input_schema.get("type") != "object":
        return False
    properties = input_schema.get("properties")
    if not isinstance(properties, dict):
        return False
    request_schema = properties.get("request")
    if not isinstance(request_schema, dict) or request_schema.get("type") != "object":
        return False
    required = input_schema.get("required")
    return isinstance(required, list) and "request" in required


def _safe_http_error(response: TransportResponse, message: str) -> TransportResponse:
    # Do not propagate endpoint response text: it may include paths, RTL,
    # licence data, or credentials echoed by an MCP server.
    return TransportResponse(
        status=response.status,
        body=json.dumps({"error": message}, separators=(",", ":")).encode("utf-8"),
        content_type="application/json",
    )


def _json_response(payload: dict[str, Any]) -> TransportResponse:
    return TransportResponse(
        status=200,
        body=json.dumps(payload, ensure_ascii=False, sort_keys=True,
                         separators=(",", ":")).encode("utf-8"),
        content_type="application/json",
    )


def _unsupported(detail: str) -> TransportResponse:
    payload = json.dumps({"error": detail}, ensure_ascii=False,
                         separators=(",", ":")).encode("utf-8")
    return TransportResponse(status=422, body=payload, content_type="application/json")


__all__ = ["MCP_COMPATIBLE_VERSIONS", "MCP_PROTOCOL_VERSION", "MCP_TOOL_PREFIX",
           "McpStreamableHttpTransport"]
