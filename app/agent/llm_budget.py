"""模型调用配额与"只记元数据"的调用日志（阶段 7）。

两道护栏合在一个包装器里，因为它们都必须作用在**每一次真实调用**上：

* **配额**：超过上限立即抛 :class:`~app.errors.QuotaExceededError`，不裁剪、不
  静默重试、也不把"少调几次"当成成功；
* **无内容记录**：只记录提供方来源、模型名、字符数与耗时，绝不记录提示词或模型
  回复正文——日志随运行归档，正文里可能含用户需求与工程代码。

默认不包装（``max_calls`` 未配置时保持既有行为），只有显式配置了
``llm.max_calls_per_run`` 或 ``LLM_MAX_CALLS_PER_RUN`` 才启用。
"""

from __future__ import annotations

import time

from app.agent.llm import StructuredLLM
from app.errors import QuotaExceededError
from app.observability.logging import get_logger

logger = get_logger("agent.llm_budget")


class CallBudgetLLM:
    """给任意 :class:`StructuredLLM` 加单次运行调用上限与元数据日志。"""

    def __init__(
        self,
        inner: StructuredLLM,
        max_calls: int,
        *,
        source: str = "",
        model: str = "",
    ) -> None:
        if max_calls < 1:
            raise ValueError("max_calls 至少为 1")
        self._inner = inner
        self._max_calls = max_calls
        self._source = source
        self._model = model
        self._calls = 0

    @property
    def calls(self) -> int:
        return self._calls

    @property
    def max_calls(self) -> int:
        return self._max_calls

    # 透传被包装客户端的可观测属性，避免装配层丢掉 token/耗时信息。
    @property
    def name(self) -> str:
        return str(getattr(self._inner, "name", "wrapped"))

    @property
    def max_tokens(self) -> int | None:
        value = getattr(self._inner, "max_tokens", None)
        return value if isinstance(value, int) else None

    @property
    def timeout_s(self) -> float | None:
        value = getattr(self._inner, "timeout_s", None)
        return float(value) if isinstance(value, (int, float)) else None

    @property
    def elapsed_s(self) -> float | None:
        value = getattr(self._inner, "elapsed_s", None)
        return float(value) if isinstance(value, (int, float)) else None

    def generate(self, *, prompt: str, hint: str = "") -> str:
        if self._calls >= self._max_calls:
            raise QuotaExceededError(
                "单次运行的模型调用次数已达上限；不自动放宽配额",
                limit=self._max_calls,
                calls=self._calls,
                source=self._source or None,
            )
        self._calls += 1
        started = time.monotonic()
        try:
            text = self._inner.generate(prompt=prompt, hint=hint)
        except Exception:
            logger.warning(
                "llm call failed",
                extra={
                    "call": self._calls,
                    "max_calls": self._max_calls,
                    "source": self._source,
                    "model": self._model,
                    "prompt_chars": len(prompt),
                    "elapsed_s": round(time.monotonic() - started, 3),
                },
            )
            raise
        logger.info(
            "llm call completed",
            extra={
                "call": self._calls,
                "max_calls": self._max_calls,
                "source": self._source,
                "model": self._model,
                "prompt_chars": len(prompt),
                "response_chars": len(text),
                "elapsed_s": round(time.monotonic() - started, 3),
            },
        )
        return text


__all__ = ["CallBudgetLLM"]
