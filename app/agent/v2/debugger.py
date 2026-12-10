"""v2 修复适配层：提示词 + 冻结的行级补丁校验器，不写盘、不碰测试台。

补丁算法本身是 E1.7 冻结的实现（:mod:`app.agent.patches`），本模块只在它外面加两件事：

* 提示词改用 v2 模板（``build_debug_prompt_v2``），硬约束由注册表渲染；
* 禁止目标按**本次设计**扩展：可见测试台、隐藏测试、参考模型与验证驱动的文件名
  在旧 ``FORBIDDEN_TARGETS``（FIFO 固定名）之外逐个补上，跨设计同样不能改测试。

拒绝原因回传给下一轮；产出的候选文本由工作流服务层负责落盘与 checksum。
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from app.agent.debug_policy import strip_bug_hints_with_map
from app.agent.llm import DEFAULT_MAX_ATTEMPTS, StructuredLLM, generate_structured
from app.agent.patches import (
    ContractSettings,
    PatchRejected,
    apply_model_patch,
    contract_from_spec,
    extract_interface,
)
from app.agent.v2.bundle_patch import BundlePatch, apply_bundle_patch
from app.agent.v2.designer import validate_rtl_source
from app.agent.v2.prompts import build_bundle_debug_prompt_v2, build_debug_prompt_v2
from app.errors import ChipDesignError, DesignGenerationError, LLMUnavailableError
from app.models.rtl_bundle import BundleTextInput, RTLBundle
from app.models.specification import DesignSpec
from app.models.workflow_contracts import content_digest
from app.verification.registry import DesignProfile


@dataclass(frozen=True)
class DebugPatch:
    """一次修复的结论。``accepted=False`` 时 ``candidate_text`` 必须为 None。"""

    accepted: bool
    rationale: str
    candidate_text: str | None = None
    rejection_code: str | None = None
    feedback: str = ""
    candidate_bundle: BundleTextInput | None = None
    audit: tuple[dict[str, object], ...] = ()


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
    tokens.extend(Path(suite.path).name for suite in (*profile.suites("visible"), *profile.suites("hidden")))
    tokens.extend(("verification_packages/", "reference_model", "mutation_v2/", "bench/mutants/"))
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

    def repair_bundle(self, *, spec: DesignSpec, bundle: RTLBundle, texts: Mapping[str, str],
                      failure_report: str, attempt: int, prior_rejection: str = "") -> DebugPatch:
        """结构化补丁有限重试；全部校验通过前不生成任何磁盘候选。"""
        if self._llm is None:
            raise LLMUnavailableError("v2 Debug 需要模型客户端（LLM_MODE=live/record/replay）")
        audit: list[dict[str, object]] = []
        feedback = prior_rejection
        code = "PATCH_REJECTED"
        for retry in range(DEFAULT_MAX_ATTEMPTS):
            rendered = build_bundle_debug_prompt_v2(
                self._profile, spec, bundle=bundle, texts=texts, failure_report=failure_report,
                prior_rejection=feedback, budget={"max_hunks": self._contract.max_hunks,
                    "max_edit_ratio": self._contract.max_edit_ratio,
                    "max_abs_changed_lines": self._contract.max_abs_changed_lines})
            patch_digest = None
            try:
                patch = generate_structured(self._llm, prompt=rendered.text, schema=BundlePatch, max_attempts=1)
                patch_digest = content_digest(patch.model_dump_json().encode("utf-8"))
                if any(token in patch.model_dump_json() for token in forbidden_targets(self._profile)):
                    raise DesignGenerationError("补丁提及受保护资产", rejection="FILE_NOT_ALLOWED")
                applied = apply_bundle_patch(bundle=bundle, texts=texts, patch=patch,
                                             spec=spec, contract=self._contract)
            except LLMUnavailableError:
                raise
            except ChipDesignError as exc:
                code = str(exc.context.get("rejection", exc.code))
                feedback = f"PATCH_REJECTED: {code}；基准与受保护资产保持不变，请重新给出精确补丁。"
                audit.append({"retry": retry + 1, "decision": "rejected", "code": code,
                              "patch_digest": patch_digest, "base_bundle_digest": bundle.digest})
                continue
            audit.append({"retry": retry + 1, "decision": "accepted", "patch_digest": patch_digest,
                          "base_bundle_digest": bundle.digest, "changed_lines": applied.changed_lines,
                          "hunks": applied.hunks})
            return DebugPatch(accepted=True, candidate_bundle=applied.candidate, audit=tuple(audit),
                              rationale=(
                                  f"第 {attempt + 1} 轮工程补丁通过原子校验："
                                  f"hunks={applied.hunks}，改动{applied.changed_lines}行"
                              ))
        return DebugPatch(accepted=False, rationale="工程补丁有限重试已用尽，原候选未修改",
                          rejection_code=code, feedback=feedback, audit=tuple(audit))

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
