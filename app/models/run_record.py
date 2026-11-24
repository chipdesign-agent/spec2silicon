"""v2 运行元数据契约（阶段 4）：状态入库，报告正文只保留 ArtifactRef。

``report`` 字段仅为旧调用方兼容而保留；MySQL 存储永远返回 ``None``，报告正文由
:func:`app.persistence.run_store.load_report` 按 ``report_ref`` 从 ArtifactStore
按需读取。列表/摘要只依赖状态列与 ``counts``，不接触 MinIO。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

ACTIVE_STATUSES: frozenset[str] = frozenset({"PENDING", "RUNNING"})
TERMINAL_STATUSES: frozenset[str] = frozenset(
    {"PASSED", "FAILED", "BLOCKED", "INTERRUPTED", "ERROR"}
)


@dataclass(frozen=True)
class RunRecord:
    """一次 v2 运行的元数据快照；不携带日志、RTL 或报告正文。"""

    run_id: str
    design: str
    status: str
    request: dict[str, Any]
    submitted_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    attempt: int = 1
    report_ref: dict[str, Any] | None = None
    #: 兼容字段；MySQL 读取路径恒为 None，正文只从 report_ref 指向的 Artifact 读取。
    report: dict[str, Any] | None = None
    errors: tuple[dict[str, Any], ...] = ()
    history: tuple[str, ...] = ()
    isolation: dict[str, Any] = field(default_factory=dict)
    #: 该次运行**实际生效**的执行环境（档位/限制/仿真器/镜像/位置）；旧记录为 None。
    environment: dict[str, Any] | None = None
    #: 收口时按阶段汇总的仿真计数摘要，供列表/摘要页直接展示。
    counts: str | None = None


__all__ = ["ACTIVE_STATUSES", "RunRecord", "TERMINAL_STATUSES"]
