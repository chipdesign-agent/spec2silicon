"""v2 修复适配层：提示词 + 冻结的行级补丁校验器，不写盘、不碰测试台。

补丁算法本身是 E1.7 冻结的实现（:mod:`app.agent.patches`），本模块只在它外面加两件事：

* 提示词改用 v2 模板（``build_debug_prompt_v2``），硬约束由注册表渲染；
* 禁止目标按**本次设计**扩展：可见测试台、隐藏测试、参考模型与验证驱动的文件名
  在旧 ``FORBIDDEN_TARGETS``（FIFO 固定名）之外逐个补上，跨设计同样不能改测试。

拒绝原因回传给下一轮；产出的候选文本由工作流服务层负责落盘与 checksum。
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from app.agent.debug_policy import strip_bug_hints_with_map
from app.agent.llm import StructuredLLM
from app.agent.patches import (
    ContractSettings,
    PatchRejected,
    apply_model_patch,
    contract_from_spec,
    extract_interface,
)
from app.agent.v2.designer import validate_rtl_source
from app.agent.v2.prompts import build_debug_prompt_v2
from app.errors import LLMUnavailableError
from app.models.specification import DesignSpec
from app.workflow.v2.registry import DesignProfile


@dataclass(frozen=True)
class DebugPatch:
    """一次修复的结论。``accepted=False`` 时 ``candidate_text`` 必须为 None。"""

    accepted: bool
    rationale: str
    candidate_text: str | None = None
    rejection_code: str | None = None
    feedback: str = ""


def forbidden_targets(profile: DesignProfile) -> tuple[str, ...]:
    """本次设计下不得被补丁提及的文件名/目录（在冻结清单之外逐个补齐）。"""
    tokens = [
        Path(profile.visible.path).name,
        Path(profile.hidden.path).name,
        Path(profile.reference_model).name,
        "conftest.py",
        "verification/",
        "verification_hidden/",
    ]
    tokens.extend(Path(path).name for path in profile.verification_support)
    tokens.extend(profile.verification_support)
    return tuple(dict.fromkeys(token for token in tokens if token))


class V2Debugger:
    """调用模型产出补丁，并用确定性校验器判定是否接受。"""

    def __init__(
        self,
        llm: StructuredLLM | None,
        *,
        profile: DesignProfile,
        contract: ContractSettings,
        label: str = "",
    ) -> None:
        self._llm = llm
        self._profile = profile
        self._contract = contract
        self._label = label

    @property
    def contract(self) -> ContractSettings:
        return self._contract

    def repair(
        self,
        *,
        spec: DesignSpec,
        rtl_text: str,
        failure_report: str,
        rtl_name: str,
        attempt: int,
        prior_rejection: str = "",
    ) -> DebugPatch:
        if self._llm is None:
            raise LLMUnavailableError("v2 Debug 需要模型客户端（LLM_MODE=live/record/replay）")
        rendered = build_debug_prompt_v2(
            self._profile,
            spec,
            rtl=rtl_text,
            failure_report=failure_report,
            prior_rejection=prior_rejection,
            contract_mode=self._contract.mode,
        )
        raw = self._llm.generate(prompt=rendered.text, hint="")

        hits = [token for token in forbidden_targets(self._profile) if token in raw]
        if hits:
            return DebugPatch(
                accepted=False,
                rationale="补丁提到受保护的测试台或参考模型",
                rejection_code="FILE_NOT_ALLOWED",
                feedback="PATCH_REJECTED: FILE_NOT_ALLOWED\n命中：" + "、".join(hits),
            )

        visible, line_map = strip_bug_hints_with_map(rtl_text)
        try:
            application = apply_model_patch(
                source=visible,
                response=raw,
                spec=spec,
                rtl_name=rtl_name,
                max_edit_ratio=self._contract.max_edit_ratio,
                max_hunks=self._contract.max_hunks,
                total_lines=len(rtl_text.splitlines()),
                line_map=line_map,
                contract_mode=self._contract.mode,
                max_abs_changed_lines=self._contract.max_abs_changed_lines,
                rewrite_ratio=self._contract.rewrite_ratio,
            )
        except PatchRejected as exc:
            return DebugPatch(
                accepted=False,
                rationale=f"第 {attempt + 1} 轮补丁被拒绝（{exc.code}）",
                rejection_code=exc.code,
                feedback=exc.as_feedback(),
            )

        validate_rtl_source(application.text, profile=self._profile)
        contract_from_spec(spec).check(
            extract_interface(application.text), require_design_name=True
        )
        return DebugPatch(
            accepted=True,
            rationale=(
                f"第 {attempt + 1} 轮补丁通过校验：hunks={application.hunks}，"
                f"改动 {application.changed_lines}/{application.total_lines} 行"
                f"（ratio={application.edit_ratio:.3f}），契约口径={self._contract.version}"
            ),
            candidate_text=application.text,
        )
