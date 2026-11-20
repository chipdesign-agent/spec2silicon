"""批次 token 总预算（Phase E1.7 / H 步）。

为什么放在 bench 层：单次 ``LLM_MAX_TOKENS`` 只是"安全阀"（防止一次调用把推理 token
烧光），回答不了"这一批最多花多少"。批次预算按**每次运行的真实 usage** 累计：

* 计费口径 ``charged = tokens_in + tokens_out``；``reasoning_tokens`` 是 completion
  的子集，**不重复计**；
* **失败运行同样计费**——tokens 已经花在端点上了，修好与否不影响账单；
* 拿不到 usage 的运行（工作流异常退出、旧录制缺字段）不猜数字，只计
  ``tokens_unknown_runs``，让"预算可能被低估"这件事本身可见；
* 达上限时停止**领取新样本**，已开始的样本跑完（一次修复是原子的，中途掐断只会
  留下一半证据）。

这个模块是纯计算，便于单测；调用方（``bench/e1/runner.py`` 与
``scripts/bench_debug.py``）只负责把每次运行的 entry 喂进来。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

#: 达到上限的这个比例时告警一次（提醒"下一批要加预算或缩数据集"）
WARN_RATIO = 0.8


def _tokens(value: object) -> int | None:
    return value if isinstance(value, int) and value >= 0 else None


class TokenBudget:
    """批次总预算；``limit is None`` 表示不限（默认）。"""

    def __init__(self, limit: int | None = None) -> None:
        if limit is not None and limit <= 0:
            raise ValueError("max_total_tokens 必须是正整数或 None（不限）")
        self.limit = limit
        self.used = 0
        self.charged_runs = 0
        self.unknown_runs = 0
        self.charged_from_failed_runs = 0
        self.warned = False

    # ------------------------------------------------------------------ 计费
    def charge(self, entry: Mapping[str, Any]) -> int:
        """把一次运行的 usage 计入预算，返回本次计入的 token 数。

        只读 entry 的 ``tokens_in`` / ``tokens_out``（与结果文件同名字段）；
        两个都不是整数时记一次 ``unknown_runs`` 并计 0，绝不按样本均值估算。
        """
        tokens_in = _tokens(entry.get("tokens_in"))
        tokens_out = _tokens(entry.get("tokens_out"))
        if tokens_in is None and tokens_out is None:
            self.unknown_runs += 1
            return 0
        charged = (tokens_in or 0) + (tokens_out or 0)
        self.used += charged
        self.charged_runs += 1
        # 失败运行的 token 也是真实开销（例如 finish_reason=length 只烧出推理内容）
        if str(entry.get("status")) not in ("PASSED", "FAILED"):
            self.charged_from_failed_runs += 1
        return charged

    # ------------------------------------------------------------------ 状态
    @property
    def exhausted(self) -> bool:
        return self.limit is not None and self.used >= self.limit

    @property
    def ratio(self) -> float | None:
        if self.limit is None:
            return None
        return round(self.used / self.limit, 4)

    def warning(self) -> str | None:
        """越过 80% 时返回一行告警（整个批次只返回一次），否则 ``None``。"""
        if self.limit is None or self.warned:
            return None
        if self.used >= self.limit * WARN_RATIO:
            self.warned = True
            return (
                f"[budget] 已达批次总预算的 {self.used / self.limit:.0%}"
                f"（used={self.used} / max_total_tokens={self.limit}）"
            )
        return None

    def stop_reason(self) -> str | None:
        if not self.exhausted:
            return None
        return (
            f"达到 --max-total-tokens={self.limit}"
            f"（已用 {self.used}，含失败调用）；停止领取新样本，已开始的样本已跑完"
        )

    def to_dict(self) -> dict[str, Any]:
        """写进结果文件元数据；字段名与命令行参数一一对应，便于复盘。"""
        return {
            "max_total_tokens": self.limit,
            "tokens_used": self.used,
            "token_budget_ratio": self.ratio,
            "token_budget_warn_ratio": WARN_RATIO,
            "token_budget_warned": self.warned,
            "token_budget_charged_runs": self.charged_runs,
            "token_budget_unknown_runs": self.unknown_runs,
            "token_budget_failed_runs_charged": self.charged_from_failed_runs,
        }
