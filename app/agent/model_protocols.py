"""三个已登记的模型协议；认证头仅由适配器在出站时产生。"""
from __future__ import annotations

import json
from collections.abc import Callable
from urllib.parse import urlencode

from app.agent.llm_http import request_bytes
from app.agent.llm_transport import SYSTEM_PROMPT
from app.agent.prompt_guard import assert_no_secrets
from app.agent.usage import account_usage, empty_usage
from app.errors import AccessDeniedError, InvalidRequestError, LLMUnavailableError
from app.settings.model_policy import ModelCatalog, ModelTarget


class ProtocolClient:
    def __init__(self, catalog: ModelCatalog, target: ModelTarget, model: str, key: str, *, max_tokens: int = 4096,
                 timeout: float = 60, send: Callable = request_bytes) -> None:
        target.require_model(model)
        if not key or not all(33 <= ord(char) <= 126 for char in key) or len(key) > 512:
            raise InvalidRequestError("模型 API Key 格式非法")
        self.catalog, self.target, self.model, self._key = catalog, target, model, key
        self.max_tokens, self.timeout_s, self._send = max_tokens, timeout, send
        self.name = target.protocol
        self.last_usage: dict[str, int] = {}
        self.total_usage = empty_usage()
        self.last_finish_reason = ""

    def _request(self, suffix: str, body: dict | None = None, *, query: dict | None = None) -> dict:
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        match self.target.protocol:
            case "openai":
                headers["Authorization"] = "Bearer " + self._key
            case "anthropic":
                headers.update({"x-api-key": self._key, "anthropic-version": "2023-06-01"})
            case "gemini":
                headers["x-goog-api-key"] = self._key
        policy, tls, networks = self.catalog.network(self.target)
        raw = self._send(self.target.base_url + suffix + ("?" + urlencode(query) if query else ""),
                         method="GET" if body is None else "POST", headers=headers,
                         body=None if body is None else json.dumps(body, ensure_ascii=False).encode(),
                         policy=policy, timeout=self.timeout_s, tls=tls, private_networks=networks,
                         approved=not self.catalog.test_loopback, allow_query=bool(query))
        try:
            value = json.loads(raw)
            if not isinstance(value, dict):
                raise ValueError
        except (ValueError, RecursionError):
            raise LLMUnavailableError("模型返回无效 JSON", reason="MODEL_INVALID_RESPONSE") from None
        if "error" in value:
            raise LLMUnavailableError("模型端点报告错误", reason="MODEL_UPSTREAM_ERROR")
        return value

    def list_models(self, *, max_pages: int = 3) -> list[str]:
        if not self.target.discover_models:
            raise LLMUnavailableError("此目标不支持模型发现，请手工选择已批准模型", reason="MODEL_DISCOVERY_UNSUPPORTED")
        found: set[str] = set()
        page: dict = {}
        for _ in range(min(3, max(1, max_pages))):
            result = self._request("/models", query=page)
            rows = result.get("models" if self.name == "gemini" else "data")
            if not isinstance(rows, list):
                raise LLMUnavailableError("模型列表响应无效", reason="MODEL_INVALID_RESPONSE")
            for item in rows[:1000]:
                if not isinstance(item, dict):
                    continue
                model = item.get("name" if self.name == "gemini" else "id")
                if not isinstance(model, str) or self._key in model:
                    continue
                if self.name == "gemini":
                    methods = item.get("supportedGenerationMethods")
                    if not isinstance(methods, list) or "generateContent" not in methods:
                        continue
                    model = model.removeprefix("models/")
                try:
                    self.target.require_model(model)
                except (AccessDeniedError, InvalidRequestError):
                    continue
                found.add(model)
            if self.name == "gemini":
                token = result.get("nextPageToken")
                field = "pageToken"
            elif self.name == "anthropic" and result.get("has_more") is True:
                token = result.get("last_id")
                field = "after_id"
            else:
                break
            if not isinstance(token, str) or not 0 < len(token) <= 512 or self._key in token or token == page.get(field):
                break
            page = {field: token}
        return sorted(found)[:100]

    def generate(self, *, prompt: str, hint: str = "") -> str:
        self.last_usage = {}
        self.last_finish_reason = ""
        if not prompt.strip():
            raise InvalidRequestError("模型提示不能为空")
        text = prompt if not hint else f"{prompt}\n\n{hint}"
        if self._key in text:
            raise AccessDeniedError("模型输入包含当前连接凭据")
        assert_no_secrets(text, where="模型请求")
        messages = [{"role": "user", "content": text}]
        try:
            if self.name == "openai":
                payload = self._request("/chat/completions", {"model": self.model, "max_tokens": self.max_tokens,
                    "stream": False, "messages": [{"role": "system", "content": SYSTEM_PROMPT}, *messages]})
                choice = payload["choices"][0]
                result = choice["message"]["content"]
                finish = choice.get("finish_reason")
                usage = payload.get("usage")
            elif self.name == "anthropic":
                payload = self._request("/messages", {"model": self.model, "max_tokens": self.max_tokens,
                                                     "system": SYSTEM_PROMPT, "messages": messages})
                result = "".join(item.get("text", "") for item in payload["content"] if item.get("type") == "text")
                finish = {"end_turn": "stop", "max_tokens": "length", "stop_sequence": "stop", "refusal": "content_filter"}.get(payload.get("stop_reason"))
                data = payload.get("usage") or {}
                usage = {"prompt_tokens": data.get("input_tokens"), "completion_tokens": data.get("output_tokens")}
            else:
                payload = self._request(f"/models/{self.model}:generateContent", {
                    "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
                    "contents": [{"role": "user", "parts": [{"text": text}]}],
                    "generationConfig": {"maxOutputTokens": self.max_tokens}})
                choice = payload["candidates"][0]
                result = "".join(part.get("text", "") for part in choice["content"]["parts"] if not part.get("thought"))
                finish = {"STOP": "stop", "MAX_TOKENS": "length", "SAFETY": "content_filter"}.get(choice.get("finishReason"))
                data = payload.get("usageMetadata") or {}
                usage = {"prompt_tokens": data.get("promptTokenCount"), "completion_tokens": data.get("candidatesTokenCount"),
                         "total_tokens": data.get("totalTokenCount")}
        except (KeyError, IndexError, TypeError, AttributeError):
            raise LLMUnavailableError("模型响应结构无效", reason="MODEL_INVALID_RESPONSE") from None
        self.last_usage = {k: v for k, v in (usage.items() if isinstance(usage, dict) else ())
                           if k in {"prompt_tokens", "completion_tokens", "total_tokens"} and type(v) is int and 0 <= v <= 2**31 - 1}
        self.last_finish_reason = finish if isinstance(finish, str) and finish in {"stop", "length", "content_filter"} else ""
        failed = (not isinstance(result, str) or not result.strip() or self._key in result
                  or self.last_finish_reason in {"length", "content_filter"})
        account_usage(self.total_usage, self.last_usage, failed=failed)
        if failed:
            raise LLMUnavailableError("模型未产生可接受的完整结果", reason="MODEL_INVALID_RESPONSE",
                                      finish_reason=self.last_finish_reason)
        assert_no_secrets(result, where="模型响应")
        return result
