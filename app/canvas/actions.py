"""局部指令、受限 RTL patch 提案与节点入口映射（F 批）。

硬边界：

* 指令 ≤ 8 KiB；Agent 只应拿到锚点允许的片段（本模块只处理元数据）；
* patch 默认只改锚点所在 RTL 文件，跨文件必须显式列明并确认；
* 禁止修改测试、Reference Model、Formal 与隐藏资产；
* 接口/参数/模块声明变化不属于局部 patch，直接拒绝并引导 New run；
* ``rerun_from_node`` 只映射 spec/design/verify/eda 入口，不降低 required 阶段。
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from app.canvas.anchors import (
    anchor_for,
    digest,
    graph_revision,
    verify_file_claims,
    verify_node_request,
)
from app.canvas.models import (
    EDA_STAGES,
    MAX_DIFF_CHARS,
    MAX_INSTRUCTION_BYTES,
    MAX_PATCH_BYTES,
    MAX_PATCH_FILES,
    MIN_INSTRUCTION_CHARS,
    PatchChange,
    PatchProposal,
    ReproductionManifest,
    RerunPlan,
    RunSnapshot,
    StageSnapshot,
)
from app.errors import ConflictError, InvalidRequestError
from app.security.scope import ResourceScope

#: 入口顺序；Canvas 只能选择"更早"的入口，不能越过中间阶段。
ENTRY_RANK: dict[str, int] = {"spec": 0, "design": 1, "verify": 2, "eda": 3}

#: 不属于局部 RTL patch 的路径前缀/片段。
_FORBIDDEN_PREFIXES: tuple[str, ...] = (
    "tests/", "test/", "formal/", "verification/", "hidden/", "assets/", ".git/",
)
_FORBIDDEN_MARKERS: tuple[str, ...] = (
    "reference", "ref_model", "golden", "assert", "sva", "hidden",
)

#: 模块头/端口/参数声明变化属于接口变化，必须走 New run。
_INTERFACE_MARKERS = re.compile(
    r"\b(input|output|inout)\b|\bparameter\b|^\s*[+-]\s*module\s+[A-Za-z_]",
    re.MULTILINE,
)
_DIFF_LINE = re.compile(r"^[+-](?![+-])")
_SOURCE_SUFFIXES = frozenset({".sv", ".v"})
_HEADER_SUFFIXES = frozenset({".svh", ".vh"})


def validate_instruction(text: str) -> str:
    """校验局部指令：非空、长度在 [12, 8 KiB]、拒绝控制字符。"""

    candidate = (text or "").strip()
    if len(candidate) < MIN_INSTRUCTION_CHARS:
        raise InvalidRequestError(
            "局部指令过短，请说明要修改的行为", limit=MIN_INSTRUCTION_CHARS
        )
    if len(candidate.encode("utf-8")) > MAX_INSTRUCTION_BYTES:
        raise InvalidRequestError(
            "局部指令超过 8 KiB 上限", limit=MAX_INSTRUCTION_BYTES
        )
    if any(ord(char) < 32 and char not in "\n\t" for char in candidate):
        raise InvalidRequestError("局部指令包含非法控制字符")
    return candidate


def patch_checksum(
    *,
    base_run_id: str,
    node_id: str,
    stage: str,
    attempt: int,
    graph_revision_value: str,
    bundle_digest: str | None,
    instruction: str,
    changes: Sequence[PatchChange],
    cross_file: bool,
    cross_file_paths: Sequence[str],
) -> str:
    """提案内容指纹（不含 proposal_id 与耗时字段）。"""

    return digest(
        {
            "schema": "canvas.patch.v1",
            "base_run_id": base_run_id,
            "node_id": node_id,
            "stage": stage,
            "attempt": attempt,
            "graph_revision": graph_revision_value,
            "bundle_digest": bundle_digest,
            "instruction": instruction,
            "cross_file": cross_file,
            "cross_file_paths": list(cross_file_paths),
            "changes": [
                {
                    "path": change.path,
                    "base_version": change.base_version,
                    "base_checksum": change.base_checksum,
                    "diff": change.diff,
                }
                for change in changes
            ],
        }
    )


def build_patch_proposal(
    snapshot: RunSnapshot,
    *,
    scope: ResourceScope,
    proposal_id: str,
    node_id: str,
    graph_revision_value: str,
    bundle_digest: str | None,
    instruction: str,
    changes: Sequence[PatchChange],
    cross_file: bool = False,
) -> PatchProposal:
    """在服务端重建锚点后生成结构化 patch 提案；不应用、不写文件。"""

    text = validate_instruction(instruction)
    anchor = verify_node_request(
        snapshot,
        scope=scope,
        node_id=node_id,
        graph_revision_value=graph_revision_value,
        bundle_digest=bundle_digest,
    )
    if not anchor.executable:
        raise InvalidRequestError(f"该节点不允许局部动作：{anchor.reason}", node_id=node_id)
    if not changes:
        raise InvalidRequestError("提案至少需要一个文件变更")
    if len(changes) > MAX_PATCH_FILES:
        raise InvalidRequestError("提案文件数超限", limit=MAX_PATCH_FILES)
    if len({change.path for change in changes}) != len(changes):
        raise InvalidRequestError("同一文件不能重复变更")
    total_bytes = sum(len(change.diff.encode("utf-8")) for change in changes)
    if total_bytes > MAX_PATCH_BYTES:
        raise InvalidRequestError("提案 Diff 总量超限", limit=MAX_PATCH_BYTES)

    for change in changes:
        _check_path(change.path)
        _check_diff(change.diff)
    verify_file_claims(
        snapshot,
        {change.path: (change.base_version, change.base_checksum) for change in changes},
    )

    default_paths = {file.path for file in anchor.files}
    extended = sorted(change.path for change in changes if change.path not in default_paths)
    if extended and not cross_file:
        raise InvalidRequestError(
            "跨文件 patch 必须在提案中列明并获得确认",
            paths=extended,
        )
    if cross_file and not extended:
        raise InvalidRequestError("标记了跨文件但未扩展任何文件", paths=extended)

    checksum = patch_checksum(
        base_run_id=snapshot.run_id,
        node_id=node_id,
        stage=anchor.stage,
        attempt=anchor.attempt,
        graph_revision_value=anchor.graph_revision,
        bundle_digest=snapshot.bundle_digest,
        instruction=text,
        changes=changes,
        cross_file=cross_file,
        cross_file_paths=extended,
    )
    notes = [
        "提案只描述受限 RTL patch；确认后才会生成新 bundle 与新 run",
        "规格版本、接口、行为或参数变化必须新建 run，不能以 patch 绕过",
    ]
    if cross_file:
        notes.append("跨文件扩展已列明：" + ", ".join(extended))
    return PatchProposal(
        proposal_id=proposal_id,
        base_run_id=snapshot.run_id,
        anchor_id=anchor.anchor_id,
        node_id=node_id,
        stage=anchor.stage,
        attempt=anchor.attempt,
        graph_revision=anchor.graph_revision,
        bundle_digest=snapshot.bundle_digest,
        instruction=text,
        instruction_checksum=digest({"instruction": text}),
        changes=tuple(changes),
        cross_file=cross_file,
        cross_file_paths=tuple(extended),
        checksum=checksum,
        notes=tuple(notes),
    )


def verify_proposal_base(snapshot: RunSnapshot, proposal: PatchProposal) -> None:
    """确认前再次校验 base 身份；任何漂移返回 409。"""

    current = graph_revision(snapshot)
    if proposal.graph_revision != current:
        raise ConflictError("执行图已变化，提案基线过期", expected=current)
    if proposal.bundle_digest != snapshot.bundle_digest:
        raise ConflictError(
            "bundle_digest 已变化，提案基线过期",
            expected=snapshot.bundle_digest,
        )
    verify_file_claims(
        snapshot,
        {
            change.path: (change.base_version, change.base_checksum)
            for change in proposal.changes
        },
    )


def _check_path(path: str) -> None:
    lower = path.casefold()
    if any(lower.startswith(prefix) or f"/{prefix}" in lower for prefix in _FORBIDDEN_PREFIXES):
        raise InvalidRequestError("patch 不能修改测试、Formal 或隐藏资产", path=path)
    name = lower.rsplit("/", 1)[-1]
    if any(marker in name for marker in _FORBIDDEN_MARKERS):
        raise InvalidRequestError("patch 不能修改测试、Reference Model 或断言资产", path=path)
    suffix = "." + name.rsplit(".", 1)[-1] if "." in name else ""
    if suffix not in _SOURCE_SUFFIXES | _HEADER_SUFFIXES:
        raise InvalidRequestError("patch 只接受 .sv/.v/.svh/.vh 文件", path=path)


def _check_diff(diff: str) -> None:
    if len(diff) > MAX_DIFF_CHARS:
        raise InvalidRequestError("单个文件 Diff 超限", limit=MAX_DIFF_CHARS)
    if any(char in diff for char in ("\x00", "\r")):
        raise InvalidRequestError("Diff 必须是纯文本并使用 \\n 换行")
    lines = [line for line in diff.splitlines() if _DIFF_LINE.match(line)]
    for line in lines:
        if _INTERFACE_MARKERS.search(line):
            raise InvalidRequestError(
                "接口、模块或参数声明变化不属于局部 RTL patch；请新建 run",
                line=line.strip()[:120],
            )


def derived_entry(stage: str) -> str:
    """节点阶段 -> 最接近的既有入口。"""

    if stage == "spec":
        return "spec"
    if stage in {"design", "lint"}:
        return "design"
    if stage in {"visible", "hidden", "debug"}:
        return "verify"
    if stage in EDA_STAGES:
        return "eda"
    return "design"


def _latest_passed(snapshot: RunSnapshot, stage: str) -> StageSnapshot | None:
    selected: StageSnapshot | None = None
    for item in snapshot.stages:
        if item.stage != stage:
            continue
        if selected is None or item.attempt > selected.attempt:
            selected = item
    if selected is None or selected.status != "PASSED":
        return None
    if selected.stage != "spec":
        if selected.bundle_digest != snapshot.bundle_digest:
            return None
        if selected.rtl_checksum != snapshot.rtl_checksum:
            return None
    if not selected.artifacts:
        return None
    return selected


def _required_stages(
    snapshot: RunSnapshot, entry: str, eda: tuple[str, ...]
) -> tuple[str, ...]:
    if entry == "spec":
        return snapshot.required_stages
    if entry == "design":
        return ("design", "lint", "visible", "hidden", *eda)
    if entry == "verify":
        return ("visible", "hidden", *eda)
    return eda


def _selected_eda(snapshot: RunSnapshot, *, tool_changed: bool) -> tuple[str, ...]:
    selected = [stage for stage in EDA_STAGES if stage in snapshot.enabled_eda_stages]
    if tool_changed and "synth" in selected:
        for dependent in ("schematic", "backend"):
            if dependent in snapshot.enabled_eda_stages and dependent not in selected:
                selected.append(dependent)
    return tuple(stage for stage in EDA_STAGES if stage in selected)


def plan_rerun(
    snapshot: RunSnapshot,
    *,
    scope: ResourceScope,
    node_id: str,
    requested_entry: str | None = None,
    tool_changed: bool = False,
    resources_changed: bool = False,
    rtl_changed: bool = False,
) -> RerunPlan:
    """把节点映射到既有入口；证据不足时退到更早入口而不是跳过门禁。"""

    anchor = anchor_for(snapshot, scope=scope, node_id=node_id)
    natural = derived_entry(anchor.stage)
    if requested_entry is not None and requested_entry not in ENTRY_RANK:
        raise InvalidRequestError("未知重跑入口", entry=requested_entry)
    entry = requested_entry or natural
    if requested_entry is not None and ENTRY_RANK[entry] > ENTRY_RANK[natural]:
        raise InvalidRequestError(
            "不支持从更晚的入口跳转；请选择该节点对应的入口或更早入口",
            node_id=node_id,
            entry=entry,
        )
    if rtl_changed and entry in {"verify", "eda"}:
        # 显式要求跳过 design 时直接拒绝；未显式指定则由服务端降到 design 入口。
        if requested_entry is not None:
            raise InvalidRequestError(
                "局部 patch 已改变 RTL，必须从 design 入口重跑",
                node_id=node_id,
                entry=entry,
            )
        entry = "design"
    if entry == "spec":
        if anchor.stage != "spec":
            raise InvalidRequestError("只有规格节点可以映射到 spec 入口", node_id=node_id)
        return RerunPlan(
            mode="new_run",
            entry="spec",
            source_node=node_id,
            required_stages=snapshot.required_stages,
            reused_stages=(),
            invalidated_stages=tuple(
                sorted({item.stage for item in snapshot.stages if item.status == "PASSED"})
            ),
            requires_confirmation=True,
            reason="规格/接口/行为/参数变化必须新建 run，局部 patch 不能表达",
            notes=("新 run 保留父 run 与历史证据引用",),
        )

    eda = _selected_eda(snapshot, tool_changed=tool_changed)
    if entry == "eda" and not eda:
        raise InvalidRequestError("该 run 未启用任何工具证据阶段，不能从 eda 入口重跑")
    notes: list[str] = ["Canvas 指令不能跳过 required 阶段或降低门禁"]
    requires_confirmation = True
    reason = ""

    if entry == "verify":
        lint = _latest_passed(snapshot, "lint")
        if lint is None:
            entry = "design"
            reason = (
                "lint 结论缺失、未通过或身份不匹配，无法安全复用前置证据；"
                "已退回到 design 入口"
            )
    if entry == "eda":
        if snapshot.dependency_manifest is None:
            entry = "verify"
            reason = "缺少依赖清单，无法证明 EDA 阶段的环境完整；已退回到 verify 入口"
        elif (
            _latest_passed(snapshot, "visible") is None
            or _latest_passed(snapshot, "hidden") is None
        ):
            entry = "verify"
            reason = (
                "公开/隐藏仿真未同时通过或身份不匹配，无法安全复用仿真证据；"
                "已退回到 verify 入口"
            )
    if entry == "verify" and _latest_passed(snapshot, "lint") is None:
        entry = "design"
        reason = (
            reason + "；" if reason else ""
        ) + "lint 证据不可复用，已退回到 design 入口"
    if entry == "design" and not reason:
        reason = (
            "RTL 已由已确认的 patch 改变，从 design 入口重跑公开/隐藏仿真与已启用阶段"
            if rtl_changed
            else "RTL 变化从 design 入口重跑全部公开/隐藏仿真与已启用后续阶段"
        )

    required = _required_stages(snapshot, entry, eda)
    reused = {
        "design": ("spec",),
        "verify": ("spec", "design", "lint"),
        "eda": ("spec", "design", "lint", "visible", "hidden"),
    }.get(entry, ())
    evidence: dict[str, object] = {}
    for stage in reused:
        item = _latest_passed(snapshot, stage)
        if item is None:
            continue
        for ref in item.artifacts:
            evidence[ref.uri] = ref
    invalidated = tuple(
        sorted(
            {
                item.stage for item in snapshot.stages
                if item.status == "PASSED" and item.stage in required
            }
        )
    )
    if tool_changed:
        notes.append("工具选择/版本变化：受影响 EDA 证据按依赖计划重跑，旧结论作废")
    if resources_changed:
        notes.append("运行资源变化：归档实际资源与批准资源，不改变门禁")
    if rtl_changed:
        notes.append("局部 patch 生成新 bundle；旧 bundle 与历史证据保持不变")
    if snapshot.resumed_from_run_id:
        notes.append(f"父 run: {snapshot.resumed_from_run_id}")
    if not reason:
        reason = f"从 {entry} 入口重跑，前置证据按身份匹配复用"
    return RerunPlan(
        mode="resume",
        entry=entry,  # type: ignore[arg-type]
        source_node=node_id,
        required_stages=required,
        reused_stages=reused,
        invalidated_stages=invalidated,
        evidence_reused=tuple(sorted(evidence.values(), key=lambda ref: ref.uri)),
        requires_confirmation=requires_confirmation,
        reason=reason,
        notes=tuple(notes),
    )


def fallback_plan(snapshot: RunSnapshot, *, scope: ResourceScope) -> RerunPlan:
    """回退：以旧 bundle 新建 run，不覆盖历史或删除失败版本。"""

    if not scope.executable:
        raise InvalidRequestError("回退只属于工作区级作用域")
    if snapshot.bundle_digest is None or not snapshot.bundle_files:
        raise InvalidRequestError("缺少完整工程清单，不能基于旧 bundle 回退")
    return RerunPlan(
        mode="new_run",
        entry="design",
        source_node=None,
        required_stages=snapshot.required_stages,
        reused_stages=(),
        invalidated_stages=(),
        requires_confirmation=True,
        reason="以旧 bundle 创建新 run；历史版本与失败版本保持不变",
        notes=("回退不会把旧 PASS 当作本次证据",),
    )


def reproduction_manifest(
    snapshot: RunSnapshot,
    *,
    plan: RerunPlan,
    proposal: PatchProposal | None = None,
    tool_changes: bool = False,
    resource_changes: bool = False,
) -> ReproductionManifest:
    """复现档案：父 run、patch、入口、复用证据与环境指纹。"""

    payload = {
        "schema": "canvas.reproduce.v1",
        "base_run_id": snapshot.run_id,
        "design": snapshot.design,
        "specification": snapshot.specification_digest,
        "bundle": snapshot.bundle_digest,
        "rtl": snapshot.rtl_checksum,
        "proposal_id": None if proposal is None else proposal.proposal_id,
        "proposal_checksum": None if proposal is None else proposal.checksum,
        "entry": plan.entry,
        "required": list(plan.required_stages),
        "reused": [ref.uri for ref in plan.evidence_reused],
        "options": snapshot.options_digest,
        "isolation": snapshot.isolation,
        "tool_changes": tool_changes,
        "resource_changes": resource_changes,
    }
    return ReproductionManifest(
        base_run_id=snapshot.run_id,
        design=snapshot.design,
        specification_digest=snapshot.specification_digest,
        base_bundle_digest=snapshot.bundle_digest,
        base_rtl_checksum=snapshot.rtl_checksum,
        proposal_id=None if proposal is None else proposal.proposal_id,
        proposal_checksum=None if proposal is None else proposal.checksum,
        entry=plan.entry,
        required_stages=plan.required_stages,
        reused_evidence=plan.evidence_reused,
        options_digest=snapshot.options_digest,
        isolation=snapshot.isolation,
        tool_changes=tool_changes,
        resource_changes=resource_changes,
        checksum=digest(payload),
    )


__all__ = [
    "ENTRY_RANK",
    "build_patch_proposal",
    "derived_entry",
    "fallback_plan",
    "patch_checksum",
    "plan_rerun",
    "reproduction_manifest",
    "validate_instruction",
    "verify_proposal_base",
]
