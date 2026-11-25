"""调用配额包装器：超限即拒绝，日志只记元数据（不含提示词/回复正文）。"""

from __future__ import annotations

import json
import logging

import pytest

from app.agent.llm import ScriptedLLM
from app.agent.llm_budget import CallBudgetLLM
from app.errors import QuotaExceededError


class _Capture(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


def _capture() -> tuple[logging.Logger, _Capture]:
    logger = logging.getLogger("chipdesign.agent.llm_budget")
    handler = _Capture()
    logger.addHandler(handler)
    # pytest 默认 root 级别是 WARNING；本用例需要看到 info 级别的元数据日志。
    handler.setLevel(logging.INFO)
    logger.setLevel(logging.INFO)
    return logger, handler


def test_calls_stop_at_the_configured_limit() -> None:
    inner = ScriptedLLM(["one", "two", "three"])
    client = CallBudgetLLM(inner, 2)
    assert client.generate(prompt="p") == "one"
    assert client.generate(prompt="p") == "two"
    with pytest.raises(QuotaExceededError) as excinfo:
        client.generate(prompt="p")
    assert excinfo.value.context["limit"] == 2
    assert excinfo.value.context["calls"] == 2
    assert client.calls == 2
    assert inner.remaining == 1  # 超限请求没有真的打到模型


def test_logs_metadata_only_never_prompt_or_reply_text() -> None:
    logger, handler = _capture()
    try:
        prompt = "需求：SECRET-PROMPT-CONTENT 请生成 FIFO"
        reply = "SECRET-REPLY-CONTENT"
        CallBudgetLLM(ScriptedLLM([reply]), 3, source="database", model="m").generate(
            prompt=prompt
        )
    finally:
        logger.removeHandler(handler)

    assert len(handler.records) == 1
    record = handler.records[0]
    dumped = json.dumps(
        {key: str(value) for key, value in vars(record).items() if not key.startswith("_")},
        ensure_ascii=False,
    )
    assert "SECRET-PROMPT-CONTENT" not in dumped
    assert "SECRET-REPLY-CONTENT" not in dumped
    assert record.prompt_chars == len(prompt)
    assert record.response_chars == len(reply)
    assert record.max_calls == 3 and record.call == 1
    assert record.source == "database" and record.model == "m"
    assert "elapsed_s" in vars(record)


def test_wrapped_client_keeps_observable_attributes() -> None:
    class _Inner(ScriptedLLM):
        name = "inner-client"
        max_tokens = 4096
        timeout_s = 30.0
        elapsed_s = 1.25

    client = CallBudgetLLM(_Inner(["x"]), 1)
    assert client.name == "inner-client"
    assert client.max_tokens == 4096
    assert client.timeout_s == 30.0
    assert client.elapsed_s == 1.25
    with pytest.raises(ValueError):
        CallBudgetLLM(_Inner(["x"]), 0)
