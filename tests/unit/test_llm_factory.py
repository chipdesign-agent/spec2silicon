"""客户端装配测试：三条路各自成型，缺配置只报 NOT_CONFIGURED，绝不降级。"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.agent.llm_factory import build_llm
from app.agent.llm_transport import (
    DEFAULT_MAX_TOKENS,
    DEFAULT_TIMEOUT_S,
    HttpChatClient,
    resolve_timeout_s,
)
from app.agent.recording import RecordingClient, ReplayClient
from app.errors import ConfigurationError, LLMUnavailableError

LIVE_ENV = {
    "LLM_MODE": "live",
    "LLM_API_KEY": "test-key-not-secret",
    "LLM_MODEL": "m1",
    "LLM_BASE_URL": "https://api.example.com/v1",
}


def test_missing_mode_reports_not_configured() -> None:
    with pytest.raises(LLMUnavailableError) as excinfo:
        build_llm({})
    error = excinfo.value
    assert error.code == "LLM_UNAVAILABLE"
    assert error.context["status"] == "NOT_CONFIGURED"
    assert error.context["missing"] == ["LLM_MODE"]


def test_invalid_mode_reports_not_configured() -> None:
    with pytest.raises(LLMUnavailableError):
        build_llm({"LLM_MODE": "maybe"})


def test_live_needs_key_and_model() -> None:
    with pytest.raises(LLMUnavailableError) as excinfo:
        build_llm({"LLM_MODE": "live", "LLM_API_KEY": "k"})
    assert "LLM_MODEL" in excinfo.value.context["missing"]


def test_live_builds_http_client_with_provenance() -> None:
    selection = build_llm(LIVE_ENV)
    assert isinstance(selection.client, HttpChatClient)
    assert selection.client.endpoint.url == "https://api.example.com/v1/chat/completions"
    assert selection.provenance.is_live
    assert "实时调用模型" in selection.describe()
    assert "test-key-not-secret" not in selection.describe()
    assert selection.probe.usable


def test_max_tokens_defaults_and_env_override() -> None:
    default = build_llm(LIVE_ENV)
    assert isinstance(default.client, HttpChatClient)
    assert default.client.max_tokens == DEFAULT_MAX_TOKENS

    raised = build_llm({**LIVE_ENV, "LLM_MAX_TOKENS": "16384"})
    assert isinstance(raised.client, HttpChatClient)
    assert raised.client.max_tokens == 16384


def test_invalid_max_tokens_is_configuration_error() -> None:
    """推理型模型需要调大上限，但取值必须显式且合法，不猜。"""
    for bad in ("lots", "0", "-1"):
        with pytest.raises(ConfigurationError, match="LLM_MAX_TOKENS"):
            build_llm({**LIVE_ENV, "LLM_MAX_TOKENS": bad})


def test_timeout_defaults_and_env_override() -> None:
    """HTTP 读超时可由 LLM_TIMEOUT_S 覆盖；未设置时用 120s 默认值。"""
    default = build_llm(LIVE_ENV)
    assert isinstance(default.client, HttpChatClient)
    assert default.client.timeout_s == DEFAULT_TIMEOUT_S
    assert default.timeout_s == DEFAULT_TIMEOUT_S

    raised = build_llm({**LIVE_ENV, "LLM_TIMEOUT_S": "300"})
    assert isinstance(raised.client, HttpChatClient)
    assert raised.client.timeout_s == 300.0
    assert raised.timeout_s == 300.0

    # 小数也接受（秒），用于把超时收紧到 30.5s 这类场景
    fractional = build_llm({**LIVE_ENV, "LLM_TIMEOUT_S": "30.5"})
    assert fractional.client.timeout_s == 30.5


def test_invalid_timeout_is_configuration_error() -> None:
    """非法超时不能悄悄退回默认值：结果文件里的超时口径必须与实际一致。"""
    for bad in ("soon", "0", "-5", "nan", "inf"):
        with pytest.raises(ConfigurationError, match="LLM_TIMEOUT_S"):
            build_llm({**LIVE_ENV, "LLM_TIMEOUT_S": bad})


def test_resolve_timeout_rejects_blank_as_default() -> None:
    assert resolve_timeout_s({}) == DEFAULT_TIMEOUT_S
    assert resolve_timeout_s({"LLM_TIMEOUT_S": "   "}) == DEFAULT_TIMEOUT_S


def test_both_models_share_the_same_timeout() -> None:
    """两个评测模型（deepseek-v4.1-flash / qwen4-max）使用同一超时口径。"""
    env = {**LIVE_ENV, "LLM_TIMEOUT_S": "300"}
    deepseek = build_llm({**env, "LLM_MODEL": "deepseek-v4.1-flash"})
    qwen = build_llm({**env, "LLM_MODEL": "qwen4-max"})
    assert deepseek.client.timeout_s == qwen.client.timeout_s == 300.0


def test_record_requires_directory() -> None:
    env = {**LIVE_ENV, "LLM_MODE": "record"}
    with pytest.raises(LLMUnavailableError, match="录制目录"):
        build_llm(env)


def test_record_wraps_http_client(tmp_path: Path) -> None:
    env = {**LIVE_ENV, "LLM_MODE": "record"}
    selection = build_llm(env, record_dir=tmp_path / "records")
    assert isinstance(selection.client, RecordingClient)
    assert selection.provenance.is_live is False
    assert "录制目录" in selection.describe()
    assert str(tmp_path / "records") in selection.describe()


def test_replay_builds_replay_client(tmp_path: Path) -> None:
    records = tmp_path / "records"
    records.mkdir()
    selection = build_llm({"LLM_MODE": "replay"}, record_dir=records)
    assert isinstance(selection.client, ReplayClient)
    assert selection.provenance.is_replay
    label = selection.describe()
    assert "非实时推理" in label
    assert "录制来源" in label


def test_replay_requires_existing_directory(tmp_path: Path) -> None:
    with pytest.raises(LLMUnavailableError) as excinfo:
        build_llm({"LLM_MODE": "replay"}, record_dir=tmp_path / "missing")
    assert excinfo.value.context["status"] == "NOT_CONFIGURED"
