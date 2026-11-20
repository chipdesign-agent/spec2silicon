"""模型用量累加（Phase 5.5 / E 项指标）。

为什么单独一小块：``live`` / ``record`` / ``replay`` 三种客户端的 ``usage`` 来源不同
（HTTP 响应、录制文件），但报告的字段必须一致，否则 ``BENCH_DEBUG.json`` 的
token 统计会随模式漂移。这里只做"把一次响应的 usage 累加进总计"，不解释业务。

约定（缺字段记 0，不猜）：
* ``calls``：真实发生的模型调用次数；
* ``tokens_in`` / ``tokens_out``：``prompt_tokens`` / ``completion_tokens``；
* ``reasoning_tokens``：``completion_tokens_details.reasoning_tokens``，接口不返回即为 0。
"""

from __future__ import annotations

from collections.abc import Mapping

USAGE_KEYS = ("calls", "tokens_in", "tokens_out", "reasoning_tokens")
#: E1.7："端点已计费但正文不可用"的调用单独计数（如 finish_reason=length）
FAILED_KEY = "failed_calls"


def empty_usage() -> dict[str, int]:
    return {key: 0 for key in USAGE_KEYS}


def _int(value: object) -> int:
    return value if isinstance(value, int) and value >= 0 else 0


def account_usage(
    total: dict[str, int], usage: Mapping[str, object] | None, *, failed: bool = False
) -> None:
    """把一次响应的 usage 累加进 ``total``（就地修改）。

    ``failed=True`` 用于"端点已经计费、但正文不可用"的调用：token 照常计入
    （批次预算必须看到这笔钱），额外 +1 ``failed_calls``；但**不计入** ``calls``——
    ``calls`` 保持"拿到可用响应"的历史语义，报告里才能分清"花了钱"与"拿到东西"。
    """
    for key in USAGE_KEYS:
        total.setdefault(key, 0)
    if failed:
        total[FAILED_KEY] = total.get(FAILED_KEY, 0) + 1
    else:
        total["calls"] += 1
    if not usage:
        return
    total["tokens_in"] += _int(usage.get("prompt_tokens"))
    total["tokens_out"] += _int(usage.get("completion_tokens"))
    details = usage.get("completion_tokens_details")
    if isinstance(details, Mapping):
        total["reasoning_tokens"] += _int(details.get("reasoning_tokens"))
