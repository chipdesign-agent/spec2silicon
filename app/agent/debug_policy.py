"""Debug 策略契约（Phase 3 引入，Phase 5 接上真实修复）。

两个实现，契约相同，因此图与节点无需改动：

* :class:`InspectOnlyPolicy`（Phase 3）—— 只记录现场，明确返回 ``give_up``，
  让主图以 FAILED 结束。这是诚实的结果：没有修复能力时不得把失败伪装成通过。
* :class:`LLMDebugPolicy`（Phase 5）—— 把规格 + 上一版 RTL + 真实失败现场交给模型，
  取回修复后的完整模块，落到 ``<example>/generated/``（write-once，历史版本不覆盖），
  再由主图重新 lint + 仿真。

约束（红线 4）：策略**只能改 RTL**；测试文件与 Reference Model 的 checksum 由工作流校验，
一旦变化立即判定失败。模型输出不可用时返回 ``give_up`` 并写明原因（不伪造修复）；
真正无法调用模型（无配置/录制缺失/传输失败）时让 ``LLMUnavailableError`` 上抛，
让整轮以 BLOCKED 结束，而不是留下一个看起来"努力过"的 FAILED。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

from app.agent.designers import write_once_versioned
from app.agent.llm import StructuredLLM
from app.agent.patches import (
    DEFAULT_MAX_ABS_CHANGED_LINES,
    DEFAULT_MAX_EDIT_RATIO,
    DEFAULT_MAX_HUNKS,
    DEFAULT_REWRITE_RATIO,
    ContractSettings,
    PatchRejected,
    apply_model_patch,
    normalize_contract_mode,
)
from app.agent.prompts import build_debug_prompt
from app.errors import DesignGenerationError
from app.models.diagnostics import FailureContext
from app.models.specification import DesignSpec

NextAction = Literal["retry", "give_up"]


# --------------------------------------------------------------------------- 契约配置


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw.strip())
    except ValueError as exc:
        raise ValueError(f"{name} 必须是整数，收到 {raw!r}") from exc


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        return float(raw.strip())
    except ValueError as exc:
        raise ValueError(f"{name} 必须是浮点数，收到 {raw!r}") from exc


def contract_settings_from_env(*, max_edit_ratio: float | None = None) -> ContractSettings:
    """由 ``CONTRACT_MODE`` / 尺寸上限环境变量构造契约设置。

    非法值（拼写错误、非数字）直接报错，不静默降级——契约口径不可被环境噪声改变。
    """
    return ContractSettings(
        mode=normalize_contract_mode(os.environ.get("CONTRACT_MODE")),
        max_edit_ratio=(
            max_edit_ratio
            if max_edit_ratio is not None
            else _env_float("MAX_EDIT_RATIO", DEFAULT_MAX_EDIT_RATIO)
        ),
        max_hunks=_env_int("MAX_HUNKS", DEFAULT_MAX_HUNKS),
        max_abs_changed_lines=_env_int("MAX_ABS_CHANGED_LINES", DEFAULT_MAX_ABS_CHANGED_LINES),
        rewrite_ratio=_env_float("REWRITE_RATIO", DEFAULT_REWRITE_RATIO),
    )


@dataclass(frozen=True)
class DebugProposal:
    """一次调试决策。``retry`` 必须给出新的 RTL 路径，否则主图不接受。"""

    hypothesis: str
    next_action: NextAction
    rationale: str = ""
    fixed_rtl_relpath: str | None = None

    def __post_init__(self) -> None:
        if self.next_action == "retry" and not self.fixed_rtl_relpath:
            raise ValueError("next_action=retry 时必须给出 fixed_rtl_relpath")


class DebugPolicy(Protocol):
    """调试策略契约。

    ``retries`` 是**已经发生的重试次数**（0 起），``max_retries`` 是允许的重试次数；
    不要用"第几次决策"推算预算（那会隐式少一次重试）。

    ``spec`` 是可选的已校验规格：需要按规格判断"修得对不对"的策略（如
    :class:`LLMDebugPolicy`）必须拿到它；拿不到时应 ``give_up``，不得盲改。
    """

    def propose(
        self,
        *,
        context: FailureContext,
        retries: int,
        max_retries: int,
        spec: DesignSpec | None = None,
    ) -> DebugProposal: ...


class InspectOnlyPolicy:
    """Phase 3 默认策略：只记录现场，不尝试修复（把失败如实暴露出来）。"""

    def propose(
        self,
        *,
        context: FailureContext,
        retries: int,
        max_retries: int,
        spec: DesignSpec | None = None,
    ) -> DebugProposal:
        del spec  # 只记录现场，不需要规格
        failed = ", ".join(test.name for test in context.failed_tests) or "未解析到失败用例名"
        return DebugProposal(
            hypothesis=(
                f"第 {context.debug_round} 轮仿真失败（{context.failure_kind.value}）："
                f"tests={context.counts.tests} failures={context.counts.failures}；"
                f"失败用例：{failed}"
            ),
            next_action="give_up",
            rationale=(
                f"已重试 {retries}/{max_retries} 次；"
                "当前策略为 InspectOnlyPolicy，只做现场收集、不自动改 RTL；"
                "如需自动修复请改用 --llm-debug（LLMDebugPolicy）。"
            ),
        )


# --------------------------------------------------------------------------- 失败现场渲染

#: 供模型阅读的失败用例消息上限（results.xml 里的 message 可能很长）
DEFAULT_MESSAGE_CHARS = 400
DEFAULT_TOTAL_CHARS = 4000

#: 缺陷样本自带的“这是 bug”注释：调试时应像真实工程一样只凭现场推理，不看提示
_HINT_COMMENT = re.compile(r"(BUG|缺陷|故意|FIXME|XXX)", re.IGNORECASE)


def _is_comment_line(line: str) -> bool:
    text = line.lstrip()
    return text.startswith("//") or text.startswith("/*") or text.startswith("*")


def strip_bug_hints_with_map(code: str) -> tuple[str, tuple[int, ...]]:
    """同 :func:`strip_bug_hints`，但返回"删后每一行来自原文件的第几行"。

    为什么需要行号映射：Phase 5.5 之后模型只能对**它看到的文本**（已去提示的版本）出行级
    补丁，而 ``locate_hit`` 要拿补丁落点去和 ``*.truth.json`` 里的原始行号范围比对。
    没有映射就只能比较"删过注释的文件行号"，定位指标会系统性偏移。
    """
    kept: list[str] = []
    origin: list[int] = []
    for index, line in enumerate(code.splitlines(), start=1):
        if _is_comment_line(line) and _HINT_COMMENT.search(line):
            continue
        kept.append(line)
        origin.append(index)
    if len(kept) == len(code.splitlines()):
        return code, tuple(origin)
    return "\n".join(kept) + "\n", tuple(origin)


def strip_bug_hints(code: str) -> str:
    """去掉注释里“这是故意缺陷/BUG 在哪”的提示行。

    只作用于**送给模型的那份文本**：磁盘上的样本文件保持原样（红线 6/4 都不碰）。
    真实工程的 RTL 不会有这种注释，留着等于把答案一起发给模型。
    局限：只处理单行注释与块注释的单行写法；不做语法级解析。
    """
    return strip_bug_hints_with_map(code)[0]


def render_failure_report(
    context: FailureContext,
    *,
    message_chars: int = DEFAULT_MESSAGE_CHARS,
    total_chars: int = DEFAULT_TOTAL_CHARS,
) -> str:
    """把结构化失败现场渲染成模型可读的文本（只含真实 results.xml 中的数据）。"""
    lines = [
        f"第 {context.debug_round} 轮仿真失败：verdict={context.verdict.value}，"
        f"kind={context.failure_kind.value}，"
        f"tests={context.counts.tests} failures={context.counts.failures} "
        f"skipped={context.counts.skipped}，seed={context.seed}",
        f"被测 RTL：{context.rtl}",
    ]
    if not context.failed_tests:
        lines.append("失败用例：（results.xml 未给出用例名，请按计数与规格逐条核对）")
    else:
        lines.append("失败用例（名字与消息均来自真实 results.xml）：")
        for test in context.failed_tests:
            message = " ".join(test.message_head.split())[:message_chars]
            lines.append(f"- {test.name}（{test.kind}）：{message or '（无消息）'}")
    text = "\n".join(lines)
    return text[:total_chars]


# --------------------------------------------------------------------------- LLM 修复策略

#: 文件名里只允许这些字符（源 RTL 的 stem 来自磁盘，不直接拼进路径）
_UNSAFE_STEM_CHARS = re.compile(r"[^0-9A-Za-z_-]+")

#: 生成产物名的轮次后缀：``_<digest>_dbg<N>_r<M>``
_GENERATED_SUFFIX = re.compile(r"_[0-9a-f]{8,64}_dbg\d+_r\d+$")


def _source_tag(rtl: str) -> str:
    """源 RTL 文件名（去扩展名）作为修复产物的区分标签。

    不带上它的话，不同缺陷样本会落到同一个文件名上，只能靠 ``_v2`` 后缀区分，
    审计时容易误读成"同一份 RTL 被反复修了几次"。

    第 N 轮修复的输入是第 N-1 轮生成的 RTL，它的文件名里已经带着
    ``_<digest>_dbg<N-1>_r1``。不剥掉的话每轮都会把整条链再前缀一遍，
    两轮之后文件名就超过 ``ArtifactRef.name`` 的 128 字符上限，导致
    pydantic 校验直接失败：样本 exit=1、不产出 JSON（E1 基线踩过）。
    因此这里先把历史轮次后缀剥到底，只留样本自己的 stem。
    """
    stem = Path(rtl).stem
    while True:
        stripped = _GENERATED_SUFFIX.sub("", stem)
        if stripped == stem:
            break
        stem = stripped
    tag = _UNSAFE_STEM_CHARS.sub("_", stem).strip("_-")
    return tag or "rtl"


def debug_rtl_filename(spec: DesignSpec, rtl: str, debug_round: int) -> str:
    """第 N 轮修复产物在 ``generated/`` 下的文件名。

    长度**不随轮次增长**：标签来自样本自己的 stem（历史轮次后缀已剥掉），
    设计名不重复前缀（staged 突变体、CirFix 的 stem 本来就叫 ``<design>_...``）。
    """
    digest = spec.digest().split(":", 1)[-1][:12]
    tag = _source_tag(rtl)
    prefix = "" if tag.startswith(f"{spec.design}_") else f"{spec.design}_"
    return f"{prefix}{tag}_{digest}_dbg{debug_round}_r1.sv"


def _reuse_or_write(out_dir: Path, filename: str, text: str) -> Path:
    """内容完全相同的既有文件直接复用；否则新建版本（永不覆盖历史）。

    为什么要复用：同一份输入在 ``replay`` 下会被反复重跑，若每次都新开版本，
    ``generated/`` 会被逐字节相同的内容撑爆，证据目录也就不再可读。
    复用只发生在"逐字节相同"时，因此不违反红线 6。

    查找范围包含历史版本（``name_v2.json`` 等）：replay 用同一个 ``run_id`` 重跑时，
    第一版之后的每次写入都必须命中已有版本，否则补丁日志会按次数膨胀，
    ``read_patch_logs`` 也会把同一轮拒绝统计多次。

    同一内容可能以多个历史版本存在，此时取**版本号最大**的那份（无后缀视为最早）：
    日志内容里记着 ``fix_relpath`` 这样的派生文件名，若每轮命中不同版本，日志本身
    就会逐轮漂移、继续制造新版本。固定命中最新一份才能让 replay 真正幂等。
    """
    target = out_dir / filename
    if target.is_file() and target.read_text(encoding="utf-8") == text:
        return target
    # 只认 "<stem>.json" 与 "<stem>_vN.json"（不能用前缀 glob：dbg1 会误伤 dbg12）
    stem, suffix = Path(filename).stem, Path(filename).suffix
    family = re.compile(rf"^{re.escape(stem)}(?:_v(\d+))?{re.escape(suffix)}$")
    newest: tuple[int, Path] | None = None
    for candidate in out_dir.iterdir():
        if not candidate.is_file():
            continue
        match = family.match(candidate.name)
        if match is None:
            continue
        try:
            if candidate.read_text(encoding="utf-8") != text:
                continue
        except OSError:  # pragma: no cover - 读不到就当不存在
            continue
        version = int(match.group(1)) if match.group(1) else 1
        if newest is None or version > newest[0]:
            newest = (version, candidate)
    if newest is not None:
        return newest[1]
    return write_once_versioned(out_dir, filename, text)


class LLMDebugPolicy:
    """Phase 5.5：模型只出行级补丁，由确定性代码应用并校验。

    Phase 5 的写法让模型"输出修复后的完整模块"，结果 4 个样本都被整模块重写：
    测试是过了，但无法证明模型定位了根因。现在改成：

    * 提示词只要 search/replace 补丁（:data:`~app.agent.prompts.DEBUG_SYSTEM_PROMPT`）；
    * 补丁由 :func:`~app.agent.patches.apply_model_patch` 应用：唯一匹配、改动占比、
      文件白名单、接口契约四条缺一不可；
    * 被拒的轮次**也计入 retry**（返回 ``retry`` + 原 RTL 路径，触发一次真实的重新仿真），
      拒绝原因写进下一轮提示词，并落成 ``generated/patches/*.json`` 证据。
    """

    def __init__(
        self,
        example_dir: Path | str,
        llm: StructuredLLM,
        *,
        subdir: str = "generated",
        label: str = "",
        max_edit_ratio: float | None = None,
        patch_log_subdir: str = "patches",
        contract: ContractSettings | None = None,
    ) -> None:
        self._example_dir = Path(example_dir).expanduser().resolve()
        self._llm = llm
        self._subdir = subdir
        self._label = label
        #: 契约口径：显式传入优先，否则由 ``CONTRACT_MODE`` 等环境变量决定（默认 soft）
        self._contract = (
            contract
            if contract is not None
            else contract_settings_from_env(max_edit_ratio=max_edit_ratio)
        )
        self._max_edit_ratio = self._contract.max_edit_ratio
        self._patch_log_subdir = patch_log_subdir
        #: 每个 run 最近一次被拒绝的原因（注入下一轮提示词；不含任何隐藏答案）
        self._rejections: dict[str, str] = {}

    @property
    def label(self) -> str:
        return self._label

    @property
    def max_edit_ratio(self) -> float:
        return self._max_edit_ratio

    @property
    def contract(self) -> ContractSettings:
        return self._contract

    def _give_up(
        self, context: FailureContext, retries: int, max_retries: int, reason: str
    ) -> DebugProposal:
        failed = ", ".join(test.name for test in context.failed_tests) or "未解析到失败用例名"
        return DebugProposal(
            hypothesis=(
                f"第 {context.debug_round} 轮失败（{context.failure_kind.value}）："
                f"failures={context.counts.failures}；失败用例：{failed}"
            ),
            next_action="give_up",
            rationale=f"{reason}（已重试 {retries}/{max_retries} 次）",
        )

    def _write_patch_log(self, context: FailureContext, payload: dict[str, object]) -> str:
        """把本轮补丁与校验结论写成证据文件（write-once，不覆盖历史）。"""
        out_dir = (self._example_dir / self._subdir / self._patch_log_subdir).resolve()
        if not out_dir.is_relative_to(self._example_dir):
            return ""
        out_dir.mkdir(parents=True, exist_ok=True)
        tag = _source_tag(context.rtl)
        payload = dict(payload)
        payload.setdefault("run_id", context.run_id)
        payload.setdefault("debug_round", context.debug_round)
        payload.setdefault("rtl", context.rtl)
        payload.setdefault("max_edit_ratio", self._max_edit_ratio)
        payload.setdefault("contract_mode", self._contract.mode)
        payload.setdefault("contract_version", self._contract.version)
        payload.setdefault("contract", self._contract.to_dict())
        text = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        filename = f"{tag}_dbg{context.debug_round}_r1.json"
        path = _reuse_or_write(out_dir, filename, text)
        return path.relative_to(self._example_dir).as_posix()

    def propose(
        self,
        *,
        context: FailureContext,
        retries: int,
        max_retries: int,
        spec: DesignSpec | None = None,
    ) -> DebugProposal:
        if spec is None:
            return self._give_up(context, retries, max_retries, "缺少已校验规格，拒绝盲改 RTL")
        if retries >= max_retries:
            # 节点也会兜底，这里先省一次模型调用（预算已用尽）
            return self._give_up(
                context, retries, max_retries, f"已达重试上限 max_retries={max_retries}"
            )

        current = (self._example_dir / context.rtl).resolve()
        if not current.is_relative_to(self._example_dir):
            return self._give_up(context, retries, max_retries, "失败 RTL 路径越出示例目录")
        if not current.is_file():
            return self._give_up(
                context, retries, max_retries, f"待修复 RTL 不存在：{context.rtl}"
            )

        source = current.read_text(encoding="utf-8")
        # 模型看到的文本 = 去掉“这是 BUG”提示注释后的版本；补丁也打在这份文本上，
        # 行号再通过 line_map 映射回原文件（locate_hit 要按原始行号判定）。
        visible, line_map = strip_bug_hints_with_map(source)
        rendered = build_debug_prompt(
            spec,
            rtl=visible,
            failure_report=render_failure_report(context),
            prior_rejection=self._rejections.get(context.run_id, ""),
            contract_mode=self._contract.mode,
        )
        source_label = self._label or getattr(self._llm, "name", "unknown")

        try:
            raw = self._llm.generate(prompt=rendered.text, hint="")
        except DesignGenerationError as exc:  # pragma: no cover - 由子类/替身触发
            return self._give_up(
                context, retries, max_retries, f"模型输出不可用，未采用：{exc.message}"
            )

        rtl_name = Path(context.rtl).name
        try:
            application = apply_model_patch(
                source=visible,
                response=raw,
                spec=spec,
                rtl_name=rtl_name,
                max_edit_ratio=self._contract.max_edit_ratio,
                max_hunks=self._contract.max_hunks,
                total_lines=len(source.splitlines()),
                line_map=line_map,
                contract_mode=self._contract.mode,
                max_abs_changed_lines=self._contract.max_abs_changed_lines,
                rewrite_ratio=self._contract.rewrite_ratio,
            )
        except PatchRejected as exc:
            feedback = exc.as_feedback()
            self._rejections[context.run_id] = feedback
            log_relpath = self._write_patch_log(
                context,
                {
                    "decision": "rejected",
                    "rejection": exc.to_dict(),
                    "response_sha256": hashlib.sha256(raw.encode("utf-8")).hexdigest(),
                    "response_chars": len(raw),
                },
            )
            return DebugProposal(
                hypothesis=(
                    f"第 {context.debug_round} 轮补丁被拒（{exc.code}）：{exc.message}；"
                    "本轮计入重试，未改动任何文件"
                ),
                next_action="retry",
                # 原 RTL 路径 = 用同一份 RTL 再仿真一次，让"被拒也消耗一轮"成为真实行为，
                # 而不是只把计数器 +1 却什么都不跑。
                rationale=(
                    f"{feedback}（已重试 {retries + 1}/{max_retries} 次；"
                    f"补丁日志 {log_relpath or '不可写'}）"
                ),
                fixed_rtl_relpath=context.rtl,
            )

        out_dir = (self._example_dir / self._subdir).resolve()
        if not out_dir.is_relative_to(self._example_dir):
            raise DesignGenerationError("生成目录越出示例目录", subdir=self._subdir)
        out_dir.mkdir(parents=True, exist_ok=True)
        filename = debug_rtl_filename(spec, context.rtl, context.debug_round)
        path = _reuse_or_write(out_dir, filename, application.text)
        log_relpath = self._write_patch_log(
            context,
            {
                "decision": "accepted",
                "fix_relpath": path.relative_to(self._example_dir).as_posix(),
                "patch": application.to_dict(),
                "response_sha256": hashlib.sha256(raw.encode("utf-8")).hexdigest(),
                "response_chars": len(raw),
            },
        )
        self._rejections.pop(context.run_id, None)

        relpath = path.relative_to(self._example_dir).as_posix()
        first, last = (
            application.touched[0] if application.touched else (0, 0)
        )
        return DebugProposal(
            hypothesis=(
                f"第 {context.debug_round} 轮失败指向 RTL 逻辑（failures="
                f"{context.counts.failures}，用例："
                f"{', '.join(test.name for test in context.failed_tests) or '未解析'}）；"
                f"补丁命中第 {first}-{last} 行（共 {application.hunks} 块）"
            ),
            next_action="retry",
            rationale=(
                f"补丁已应用并写入 {relpath}（改动 {application.changed_lines}/"
                f"{application.total_lines} 行 = {application.edit_ratio:.0%}；"
                f"来源：{source_label}；{rendered.finding_summary()}）；"
                f"测试与 Reference Model 未改动；补丁日志 {log_relpath or '不可写'}"
            ),
            fixed_rtl_relpath=relpath,
        )