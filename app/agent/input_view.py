"""输入视图隔离（Phase 3.5 E2，Phase 4 前置）。

原则：**喂给模型的只有显式字段，不是一个 State 袋子。**
State 里混着 ``run_id``、``errors``、内部路径、``ArtifactRef``，将来还会有配置；
直接 ``state`` 丢给模型既浪费上下文，也容易把不该外发的东西带出去。

本模块提供：

* :class:`LLMInputView` —— 显式的、不可变的输入视图（只含需求/规格/失败摘要/受限 RTL 片段）；
* :meth:`LLMInputView.from_spec` —— 从 ``DesignSpec`` + 需求文本构造，**不接 State**；
* :func:`assert_no_secrets` —— 构造前先扫一遍，发现疑似凭据/密钥就拒绝（fail closed）。

注意：这是"减少外发面"的工程手段，不是脱敏工具；真正的隔离要等 Docker sandbox（Phase 6）。
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field

from app.models.specification import DesignSpec

#: 单次视图里 RTL 片段的硬上限（防止把整个工程倒进提示词）
MAX_RTL_CHARS = 6000
#: 需求/失败摘要的硬上限
MAX_TEXT_CHARS = 4000

#: 疑似密钥/凭据的形态（宁可误报，不可漏报）
_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}"),
    re.compile(r"\b(?:api[_-]?key|token|secret|password)\s*[:=]\s*\S{8,}", re.IGNORECASE),
    re.compile(r"\bBearer\s+[A-Za-z0-9._-]{16,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
)


class InputViewError(ValueError):
    """输入视图构造被拒（含疑似密钥、超限等）。"""


def assert_no_secrets(text: str, *, where: str = "输入视图") -> None:
    """发现疑似密钥就抛 :class:`InputViewError`；不做静默脱敏。"""
    for pattern in _SECRET_PATTERNS:
        match = pattern.search(text)
        if match:
            raise InputViewError(
                f"{where} 里出现疑似凭据（已拒绝外发，位置 {match.start()}）："
                "请改用环境变量，不要把密钥写进需求/规格文本"
            )


def _clip(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n...（已截断，原长 {len(text)} 字符）"


@dataclass(frozen=True)
class LLMInputView:
    """一份可外发给模型的输入视图（只读、字段固定）。"""

    requirement: str
    design: str
    title: str
    parameters: Mapping[str, int | str]
    ports: tuple[tuple[str, str, int], ...]
    requirements: tuple[tuple[str, str], ...]
    corner_cases: tuple[tuple[str, str, str], ...]
    rtl_excerpt: str = ""
    failure_summary: str = ""
    extra_notes: tuple[str, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        blob = "\n".join(
            [self.requirement, self.rtl_excerpt, self.failure_summary, *self.extra_notes]
        )
        assert_no_secrets(blob)

    @classmethod
    def from_spec(
        cls,
        spec: DesignSpec,
        requirement: str,
        *,
        rtl_excerpt: str = "",
        failure_summary: str = "",
        extra_notes: tuple[str, ...] = (),
    ) -> LLMInputView:
        return cls(
            requirement=_clip(requirement, MAX_TEXT_CHARS),
            design=spec.design,
            title=spec.title,
            parameters=dict(spec.parameters),
            ports=tuple((port.name, port.direction, port.width) for port in spec.ports),
            requirements=tuple((req.id, req.statement) for req in spec.functional_requirements),
            corner_cases=tuple(
                (case.id, case.condition, case.expected) for case in spec.corner_cases
            ),
            rtl_excerpt=_clip(rtl_excerpt, MAX_RTL_CHARS),
            failure_summary=_clip(failure_summary, MAX_TEXT_CHARS),
            extra_notes=tuple(_clip(note, MAX_TEXT_CHARS) for note in extra_notes),
        )

    def render(self) -> str:
        """渲染成确定性的提示词片段（不含任何 State/配置/路径）。"""
        lines = [
            "## 设计",
            f"- 名称：{self.design}",
            f"- 标题：{self.title}",
            "- 参数："
            + ", ".join(f"{key}={value}" for key, value in sorted(self.parameters.items())),
            "",
            "## 端口",
        ]
        lines.extend(
            f"- {name} ({direction}, width={width})"
            for name, direction, width in self.ports
        )
        lines.extend(["", "## 需求（不可改写）"])
        lines.extend(f"- {rid}: {statement}" for rid, statement in self.requirements)
        lines.extend(["", "## 边界用例（不可改写）"])
        lines.extend(
            f"- {cid}: 当 {condition} 时，期望 {expected}"
            for cid, condition, expected in self.corner_cases
        )
        if self.rtl_excerpt:
            lines.extend(
                ["", "## RTL 片段（只读参考）", "```systemverilog", self.rtl_excerpt, "```"]
            )
        if self.failure_summary:
            lines.extend(["", "## 失败摘要（来自 results.xml 的真实计数）", self.failure_summary])
        if self.extra_notes:
            lines.extend(["", "## 备注"])
            lines.extend(f"- {note}" for note in self.extra_notes)
        return "\n".join(lines)

    @property
    def digest_input(self) -> str:
        """用于计算视图指纹的稳定文本（便于 record/replay 对齐同一次输入）。"""
        return self.render()