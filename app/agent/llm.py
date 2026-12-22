"""LLM 输出契约：Pydantic 结构化校验 + 有限次重试。

红线要求（AGENTS.md）：LLM 输出一律用 Pydantic Structured Output 校验，校验失败有限次重试。
本模块把这条要求做成唯一入口 :func:`generate_structured`：

* 模型只负责"产出文本"，校验由 pydantic 完成，模型无权自报成功；
* 重试次数有上限，超出即抛 :class:`~app.errors.StructuredOutputError`，由节点记录为错误；
* Phase 3 的 :class:`ScriptedLLM` 是可审计的确定性回放（也是 Phase 4 replay 的雏形），
  不做任何网络访问。
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from pydantic import BaseModel, ValidationError

from app.errors import LLMUnavailableError, StructuredOutputError
from app.observability.logging import get_logger

logger = get_logger("agent.llm")

DEFAULT_MAX_ATTEMPTS = 3


class StructuredLLM(Protocol):
    """最小契约：给提示词，返回**文本**；解析与校验由调用方完成。"""

    def generate(self, *, prompt: str, hint: str = "") -> str: ...


class ScriptedLLM:
    """按顺序回放预置文本（确定性，不发网络请求）。

    用于两件事：
    * 单元测试里模拟"模型返回非法/合法 JSON"的不同分支；
    * Phase 4 ``LLM_MODE=replay`` 读取录制结果的最小实现。
    """

    def __init__(self, responses: Sequence[str], *, name: str = "scripted") -> None:
        self._responses = tuple(responses)
        self._cursor = 0
        self._name = name

    @property
    def name(self) -> str:
        return self._name

    @property
    def remaining(self) -> int:
        return len(self._responses) - self._cursor

    def generate(self, *, prompt: str, hint: str = "") -> str:
        if self._cursor >= len(self._responses):
            raise LLMUnavailableError(
                "脚本化响应已用尽（replay 无更多录制结果）",
                llm=self._name,
                consumed=self._cursor,
            )
        response = self._responses[self._cursor]
        self._cursor += 1
        logger.debug(
            "scripted llm response consumed",
            extra={"llm": self._name, "index": self._cursor, "chars": len(response)},
        )
        return response


def generate_structured[ModelT: BaseModel](
    client: StructuredLLM | None,
    *,
    prompt: str,
    schema: type[ModelT],
    hint: str = "",
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
) -> ModelT:
    """调用模型并把输出校验成 ``schema``；失败重试，超限即抛错。"""
    if client is None:
        raise LLMUnavailableError("未配置 LLM 客户端（需要 LLM_MODE=live/record/replay）")
    if max_attempts < 1:
        raise ValueError("max_attempts 至少为 1")

    last_error: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        raw = client.generate(prompt=prompt, hint=hint)
        try:
            return schema.model_validate_json(raw)
        except ValidationError as exc:
            last_error = exc
            logger.warning(
                "structured output rejected",
                extra={
                    "schema": schema.__name__,
                    "attempt": attempt,
                    "max_attempts": max_attempts,
                    "errors": len(exc.errors()),
                },
            )
    raise StructuredOutputError(
        f"LLM 输出未能通过 {schema.__name__} 校验（已重试 {max_attempts} 次）",
        schema=schema.__name__,
        attempts=max_attempts,
        validation_errors=last_error.error_count() if last_error is not None else 0,
    ) from None