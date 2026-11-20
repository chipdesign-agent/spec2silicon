"""v2 RTL 生成：只产出文本，不碰磁盘、不改示例目录。

与旧 :class:`app.agent.designers.LLMDesigner` 的差别：

* 输入是 :class:`DesignProfile` + 已校验规格，提示词由 v2 独立模板渲染；
* 输出是 :class:`CandidateRTL`（文本 + 来源），落盘、命名、checksum 由工作流服务层负责，
  因此生成结果可以写进独立 scratch，而不会污染 ``examples/<design>/generated/``；
* 结构校验与旧实现同强度：唯一代码块、无占位符、完整 module/endmodule、模块名固定、
  单文件自包含；端口/参数由服务层用 :func:`app.agent.patches.extract_interface` 复核。
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from app.agent.designers import extract_systemverilog
from app.agent.llm import StructuredLLM
from app.agent.v2.prompts import build_rtl_prompt_v2
from app.errors import DesignGenerationError
from app.models.specification import DesignSpec
from app.workflow.v2.registry import DesignProfile

#: ``\\bmodule\\b`` 不会命中 ``endmodule``（前导字符是单词字符）
_MODULE_RE = re.compile(r"\bmodule\b")
_INCLUDE_RE = re.compile(r"^\s*`include\b", re.MULTILINE)


@dataclass(frozen=True)
class CandidateRTL:
    """一次生成的产物：只有文本与来源，落盘由调用方决定。"""

    text: str
    source: str
    rationale: str = ""


def validate_rtl_source(text: str, *, profile: DesignProfile) -> str:
    """单文件自包含与唯一模块校验（在 ``extract_systemverilog`` 之后执行）。"""
    if _INCLUDE_RE.search(text):
        raise DesignGenerationError("RTL 不允许 `include：必须是单文件自包含模块")
    modules = _MODULE_RE.findall(text)
    if len(modules) != 1:
        raise DesignGenerationError(
            "RTL 必须恰好包含一个 module 声明", modules=len(modules)
        )
    if not re.search(rf"\bmodule\s+{re.escape(profile.top)}\b", text):
        raise DesignGenerationError("模块名与注册顶层不一致", top=profile.top)
    return text


class V2RTLDesigner:
    """调用模型生成 RTL；本类不做任何文件读写。"""

    def __init__(self, llm: StructuredLLM | None, *, profile: DesignProfile, label: str = ""):
        self._llm = llm
        self._profile = profile
        self._label = label

    def design(self, *, spec: DesignSpec, attempt: int) -> CandidateRTL:
        if self._llm is None:
            raise DesignGenerationError("未配置 LLM 客户端，无法生成 RTL")
        rendered = build_rtl_prompt_v2(self._profile, spec)
        raw = self._llm.generate(prompt=rendered.text, hint="")
        code = extract_systemverilog(raw, design=self._profile.top)
        validate_rtl_source(code, profile=self._profile)
        source = self._label or getattr(self._llm, "name", "unknown")
        return CandidateRTL(
            text=code,
            source=f"v2-llm:{source}",
            rationale=(
                f"v2 模型生成（attempt={attempt}，{len(code)} 字符；"
                f"{rendered.finding_summary()}）"
            ),
        )
