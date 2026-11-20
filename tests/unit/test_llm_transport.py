"""传输层测试：OpenAI 兼容客户端只做"一次 POST → 一段文本"，失败必须报错。"""

from __future__ import annotations

import io
import json
import logging

import pytest

from app.agent.llm_transport import (
    WARN_COMPLETION_TOKENS,
    Endpoint,
    HttpChatClient,
    redact,
)
from app.errors import ConfigurationError, LLMUnavailableError
from app.observability.logging import configure_logging


def _endpoint(base_url: str, *, key: str = "test-key-not-secret") -> Endpoint:
    return Endpoint(base_url=base_url, api_key=key, model="stub-model", timeout_s=5.0)


def _client(stub) -> HttpChatClient:  # noqa: ANN001 - 夹具对象
    return HttpChatClient(_endpoint(stub.base_url))


def test_generate_returns_message_content(llm_stub) -> None:  # noqa: ANN001
    llm_stub.reply_text = '{"design": "fifo"}'
    text = _client(llm_stub).generate(prompt="整理规格", hint="输出 JSON")
    assert text == '{"design": "fifo"}'
    request = llm_stub.requests[0]
    assert request["model"] == "stub-model"
    assert request["stream"] is False
    assert request["messages"][0]["role"] == "system"
    assert "整理规格" in request["messages"][-1]["content"]
    assert "输出 JSON" in request["messages"][-1]["content"]
    assert llm_stub.headers[0]["Authorization"].startswith("Bearer ")


def test_usage_is_recorded(llm_stub) -> None:  # noqa: ANN001
    client = _client(llm_stub)
    client.generate(prompt="x")
    assert client.last_usage["completion_tokens"] == 2


def test_finish_reason_is_recorded(llm_stub) -> None:  # noqa: ANN001
    """finish_reason 要能被录制元数据与基准报告取到（诊断停在哪里用）。"""
    client = _client(llm_stub)
    client.generate(prompt="x")
    assert client.last_finish_reason == "stop"


def _warnings_from(stream: io.StringIO) -> list[dict]:
    rows = [json.loads(line) for line in stream.getvalue().splitlines() if line.strip()]
    return [row for row in rows if row.get("level") == "WARNING"]


def test_completion_above_warning_threshold_logs_warning(llm_stub) -> None:  # noqa: ANN001
    stream = io.StringIO()
    configure_logging(json_output=True, stream=stream, force=True, level=logging.DEBUG)
    llm_stub.raw_body = json.dumps(
        {
            "choices": [{"finish_reason": "stop", "message": {"content": "OK"}}],
            "usage": {
                "prompt_tokens": 1200,
                "completion_tokens": WARN_COMPLETION_TOKENS + 1,
                "completion_tokens_details": {"reasoning_tokens": WARN_COMPLETION_TOKENS},
            },
        }
    )
    _client(llm_stub).generate(prompt="x")

    warnings = _warnings_from(stream)
    assert warnings, "超过告警阈值的单次调用必须留下 WARNING"
    hit = warnings[-1]
    assert hit["completion_tokens"] == WARN_COMPLETION_TOKENS + 1
    assert hit["reasoning_tokens"] == WARN_COMPLETION_TOKENS
    assert hit["warn_threshold"] == WARN_COMPLETION_TOKENS
    assert hit["finish_reason"] == "stop"


def test_completion_at_or_below_threshold_logs_no_warning(llm_stub) -> None:  # noqa: ANN001
    stream = io.StringIO()
    configure_logging(json_output=True, stream=stream, force=True, level=logging.DEBUG)
    llm_stub.raw_body = json.dumps(
        {
            "choices": [{"finish_reason": "stop", "message": {"content": "OK"}}],
            "usage": {"prompt_tokens": 1200, "completion_tokens": 12265},
        }
    )
    _client(llm_stub).generate(prompt="x")
    assert _warnings_from(stream) == []


def test_content_parts_are_joined(llm_stub) -> None:  # noqa: ANN001
    llm_stub.raw_body = json.dumps(
        {"choices": [{"message": {"content": [{"type": "text", "text": "AB"}, {"text": "CD"}]}}]}
    )
    assert _client(llm_stub).generate(prompt="x") == "ABCD"


def test_http_error_is_reported_and_key_redacted(llm_stub) -> None:  # noqa: ANN001
    llm_stub.status = 401
    llm_stub.raw_body = json.dumps(
        {"error": {"message": "bad key sk-abcdef1234567890 (Bearer abc.def-ghi)"}}
    )
    with pytest.raises(LLMUnavailableError) as excinfo:
        _client(llm_stub).generate(prompt="x")
    message = str(excinfo.value)
    assert "HTTP 401" in message
    assert "sk-abcdef1234567890" not in message
    assert "abc.def-ghi" not in message
    assert excinfo.value.context["status"] == 401


def test_non_json_body_is_rejected(llm_stub) -> None:  # noqa: ANN001
    llm_stub.raw_body = "<html>gateway</html>"
    with pytest.raises(LLMUnavailableError, match="不是 JSON"):
        _client(llm_stub).generate(prompt="x")


def test_empty_content_is_rejected(llm_stub) -> None:  # noqa: ANN001
    llm_stub.reply_text = "   "
    with pytest.raises(LLMUnavailableError, match="空内容"):
        _client(llm_stub).generate(prompt="x")


def test_length_finish_reason_points_at_token_budget(llm_stub) -> None:  # noqa: ANN001
    """推理型模型会把 completion token 花在 reasoning_content 上，正文为空。"""
    llm_stub.raw_body = json.dumps(
        {
            "choices": [
                {
                    "finish_reason": "length",
                    "message": {"content": "", "reasoning_content": "思考中"},
                }
            ],
            "usage": {
                "completion_tokens": 4096,
                "completion_tokens_details": {"reasoning_tokens": 4096},
            },
        }
    )
    with pytest.raises(LLMUnavailableError) as excinfo:
        _client(llm_stub).generate(prompt="x")
    message = str(excinfo.value)
    assert "finish_reason=length" in message
    assert "LLM_MAX_TOKENS" in message
    assert excinfo.value.context["reasoning_tokens"] == 4096


def test_empty_content_failure_is_still_billed(llm_stub) -> None:  # noqa: ANN001
    """E1.7：端点已计费但正文不可用 → token 计入累计用量，另计 failed_calls。

    批次总预算按真实开销算；如果这类调用不计入，最贵的一类失败会被漏掉。
    """
    llm_stub.raw_body = json.dumps(
        {
            "choices": [
                {
                    "finish_reason": "length",
                    "message": {"content": "", "reasoning_content": "思考中"},
                }
            ],
            "usage": {
                "prompt_tokens": 700,
                "completion_tokens": 4096,
                "completion_tokens_details": {"reasoning_tokens": 4096},
            },
        }
    )
    client = _client(llm_stub)
    with pytest.raises(LLMUnavailableError):
        client.generate(prompt="x")

    assert client.total_usage["tokens_in"] == 700
    assert client.total_usage["tokens_out"] == 4096
    assert client.total_usage["failed_calls"] == 1
    # 没拿到可用响应，不算成功调用（历史语义不变）
    assert client.total_usage["calls"] == 0


def test_connection_refused_is_reported() -> None:
    client = HttpChatClient(_endpoint("http://127.0.0.1:9/v1"))
    with pytest.raises(LLMUnavailableError, match="无法连接模型端点"):
        client.generate(prompt="x")


def test_empty_prompt_is_not_sent(llm_stub) -> None:  # noqa: ANN001
    with pytest.raises(LLMUnavailableError, match="prompt 不能为空"):
        _client(llm_stub).generate(prompt="   ")
    assert llm_stub.requests == []


def test_plain_http_to_remote_host_is_refused() -> None:
    with pytest.raises(ConfigurationError, match="回环"):
        Endpoint(base_url="http://api.example.com/v1", api_key="k", model="m")


def test_https_and_loopback_are_allowed() -> None:
    assert Endpoint(base_url="https://api.example.com/v1", api_key="k", model="m").url.endswith(
        "/chat/completions"
    )
    assert Endpoint(base_url="http://localhost:8000/v1", api_key="k", model="m").host


def test_missing_credentials_are_configuration_errors() -> None:
    with pytest.raises(ConfigurationError, match="LLM_API_KEY"):
        Endpoint(base_url="https://api.example.com/v1", api_key=" ", model="m")
    with pytest.raises(ConfigurationError, match="LLM_MODEL"):
        Endpoint(base_url="https://api.example.com/v1", api_key="k", model="")


def test_endpoint_repr_hides_key() -> None:
    endpoint = Endpoint(base_url="https://api.example.com/v1", api_key="sk-secret-123", model="m")
    assert "sk-secret-123" not in repr(endpoint)
    assert "sk-secret-123" not in endpoint.describe()


def test_redact_clips_and_masks() -> None:
    text = "Bearer abc.def" + "x" * 600
    scrubbed = redact(text)
    assert "abc.def" not in scrubbed
    assert "<redacted>" in scrubbed
    assert len(scrubbed) < 500
