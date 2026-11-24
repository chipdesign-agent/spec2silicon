"""确定性工具路由（D 批）。

顺序固定（计划 D 批）：

1. Scope 可见且获准；
2. 能力/参数兼容（含已批准 adapter/parser、Formal task 与 mode）；
3. 启用与健康（``UNKNOWN`` 只在显式允许未验证开源工具时可用）；
4. 用户显式选择（严格绑定）；
5. 策略优先级；
6. 稳定 ID 决胜。

每个淘汰候选都留下原因；Formal 永不回退，回退需要显式许可、等价语义且每阶段
最多一次。本模块不做 IO：候选由 store 装配，健康过期在这里按 ``UNKNOWN`` 处理。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from app.errors import InvalidRequestError, UnsupportedToolError
from app.registry.models import (
    CANDIDATE_LIMIT,
    CandidateRejection,
    EntryKind,
    EntryStatus,
    HealthState,
    RegistryCandidate,
    RejectionReason,
    RouteDecision,
    RouteRequest,
    Stage,
    ToolCapability,
    ToolSelection,
    utcnow,
    validate_params,
)


@dataclass(frozen=True)
class _Eligible:
    """通过筛选的候选：附带本次请求解析出的能力、参数与健康状态。"""

    candidate: RegistryCandidate
    capability: ToolCapability
    params: dict[str, str]
    health: HealthState

    @property
    def entry_id(self) -> str:
        return self.candidate.entry.entry_id


def resolve(
    candidates: Sequence[RegistryCandidate], request: RouteRequest
) -> RouteDecision:
    """在给定候选集中做出唯一结论；不修改任何候选或外部状态。"""

    if len(candidates) > CANDIDATE_LIMIT:
        raise InvalidRequestError("候选工具超过上限", limit=CANDIDATE_LIMIT)
    moment = request.now or utcnow()
    rejections: list[CandidateRejection] = []
    eligible: list[_Eligible] = []
    for candidate in sorted(candidates, key=lambda item: item.entry.entry_id):
        screened = _screen(candidate, request, moment)
        if isinstance(screened, CandidateRejection):
            rejections.append(screened)
            continue
        eligible.append(screened)

    if request.requested_entry_id is not None:
        requested = next(
            (item for item in eligible if item.entry_id == request.requested_entry_id),
            None,
        )
        if requested is not None:
            _mark_not_selected(eligible, requested, rejections)
            return _decision(
                request, requested, rejections=rejections, strict=True, now=moment
            )
        return _fallback(candidates, eligible, rejections, request, moment)

    if not eligible:
        if not rejections:  # pragma: no cover - 理论不可达，保持显式
            rejections.append(
                CandidateRejection(
                    entry_id=request.requested_entry_id or "none",
                    revision=1,
                    reason=RejectionReason.REQUESTED_UNKNOWN,
                    detail="可见目录中没有候选",
                )
            )
        return _decision(request, None, rejections=rejections, now=moment)

    selected = min(eligible, key=lambda item: _rank(item, request))
    _mark_not_selected(eligible, selected, rejections)
    return _decision(request, selected, rejections=rejections, now=moment)


def require_selected(decision: RouteDecision) -> ToolSelection:
    """执行入口使用：没有选中工具时返回明确状态，绝不静默降级。"""

    if decision.selected is not None:
        return decision.selected
    reasons = sorted({item.reason.value for item in decision.rejections})
    raise UnsupportedToolError(
        "没有可用的已登记工具",
        stage=decision.stage.value,
        reasons=reasons,
    )


# --------------------------------------------------------------------------- 筛选


def _screen(
    candidate: RegistryCandidate, request: RouteRequest, now: datetime
) -> _Eligible | CandidateRejection:
    """返回通过筛选的条目，或一条带原因的拒绝。"""

    entry = candidate.entry
    revision = candidate.revision
    revision_no = revision.revision

    if not entry.visible_in(request.scope):
        return _reject(candidate, RejectionReason.SCOPE, "条目不属于当前空间")
    if entry.kind is not EntryKind.TOOL:
        return _reject(
            candidate, RejectionReason.NOT_EXECUTABLE, "组件/协议网关不是执行器"
        )
    if entry.status is EntryStatus.TOMBSTONED:
        return _reject(candidate, RejectionReason.TOMBSTONED, "条目已墓碑")
    if entry.status is EntryStatus.DISABLED:
        return _reject(candidate, RejectionReason.DISABLED, "条目已禁用")
    if revision_no != entry.current_revision:
        return _reject(candidate, RejectionReason.REVISION_MISMATCH, "不是当前 revision")

    capability = revision.capability(request.stage)
    if capability is None:
        return _reject(
            candidate, RejectionReason.STAGE_UNSUPPORTED, f"未声明 {request.stage.value} 能力"
        )
    if not revision.adapter_approved:
        return _reject(
            candidate,
            RejectionReason.ADAPTER_NOT_APPROVED,
            f"{revision.adapter}/{revision.parser} 未获批准",
        )

    if request.stage is Stage.FORMAL:
        task = capability.formal_task(request.formal_task_id or "")
        if task is None:
            return _reject(
                candidate,
                RejectionReason.FORMAL_TASK_UNREGISTERED,
                f"未登记 task {request.formal_task_id}",
            )
        if request.formal_mode is not None and task.mode is not request.formal_mode:
            # 动态注册不能把 prove 降级成 bmc，也不能反向提级。
            return _reject(
                candidate,
                RejectionReason.FORMAL_MODE_MISMATCH,
                f"登记 mode={task.mode.value}，请求 mode={request.formal_mode.value}",
            )

    try:
        params = validate_params(revision.params, request.params)
    except InvalidRequestError as exc:
        return _reject(candidate, RejectionReason.PARAMS, exc.message)

    health = candidate.health.state_at(now)
    if health is HealthState.UNHEALTHY:
        return _reject(candidate, RejectionReason.HEALTH, "健康检查为 UNHEALTHY")
    if health is HealthState.UNKNOWN and not _unknown_allowed(entry, request):
        return _reject(
            candidate,
            RejectionReason.HEALTH_UNKNOWN,
            "健康状态未知，且未允许未验证的开源工具",
        )
    if request.require_signoff and not capability.signoff:
        return _reject(candidate, RejectionReason.SIGNOFF_REQUIRED, "该能力未声明 signoff")
    if request.stage is Stage.SYNTH and capability.signoff:
        return _reject(
            candidate, RejectionReason.SYNTH_SIGNOFF_FORBIDDEN, "综合只提供演示级结果"
        )

    return _Eligible(candidate=candidate, capability=capability, params=params, health=health)


def _unknown_allowed(candidate_entry, request: RouteRequest) -> bool:
    """UNKNOWN 只对开源、非 Formal、且请求显式放宽时可用。"""

    return (
        request.allow_unverified_open_source
        and request.stage is not Stage.FORMAL
        and not request.require_signoff
        and candidate_entry.source_kind.value == "open_source"
    )


def _reject(
    candidate: RegistryCandidate, reason: RejectionReason, detail: str
) -> CandidateRejection:
    return CandidateRejection(
        entry_id=candidate.entry.entry_id,
        revision=candidate.revision.revision,
        reason=reason,
        detail=detail,
    )


# --------------------------------------------------------------------------- 回退


def _fallback(
    candidates: Sequence[RegistryCandidate],
    eligible: list[_Eligible],
    rejections: list[CandidateRejection],
    request: RouteRequest,
    now: datetime,
) -> RouteDecision:
    """显式请求不可用时的回退：默认拒绝，条件满足才选等价备选。"""

    if request.requested_entry_id is None:  # 调用方保证非 None；防御性报错而非断言
        raise InvalidRequestError("回退必须有原始请求工具")
    requested_id = request.requested_entry_id
    requested_reasons = [
        item.reason for item in rejections if item.entry_id == requested_id
    ]
    if request.stage is Stage.FORMAL:
        rejections.append(
            _synthetic(request, RejectionReason.FORMAL_NO_FALLBACK, "Formal 不允许回退")
        )
        return _decision(request, None, rejections=rejections, now=now)
    if not request.allow_fallback:
        rejections.append(
            _synthetic(
                request, RejectionReason.FALLBACK_NOT_ALLOWED, "请求未允许回退"
            )
        )
        return _decision(request, None, rejections=rejections, now=now)
    if request.fallback_used:
        rejections.append(
            _synthetic(request, RejectionReason.FALLBACK_EXHAUSTED, "本阶段已回退过一次")
        )
        return _decision(request, None, rejections=rejections, now=now)
    if not requested_reasons and not any(
        item.entry.entry_id == requested_id for item in candidates
    ):
        rejections.append(
            _synthetic(request, RejectionReason.REQUESTED_UNKNOWN, "请求的工具不在可见目录")
        )
        return _decision(request, None, rejections=rejections, now=now)

    original = _requested_capability(candidates, request)
    if original is None:
        rejections.append(
            _synthetic(
                request,
                RejectionReason.EQUIVALENCE_REQUIRED,
                "原始工具未声明该阶段能力，无法判定等价",
            )
        )
        return _decision(request, None, rejections=rejections, now=now)

    equivalents = [
        item
        for item in eligible
        if item.capability.equivalence_class == original.equivalence_class
        and item.capability.signoff == original.signoff
    ]
    if not equivalents:
        rejections.append(
            _synthetic(
                request,
                RejectionReason.EQUIVALENCE_REQUIRED,
                "没有具备批准等价语义的备选",
            )
        )
        return _decision(request, None, rejections=rejections, now=now)

    selected = min(equivalents, key=lambda item: _rank(item, request))
    _mark_not_selected(eligible, selected, rejections)
    reason = "、".join(item.value for item in requested_reasons) or "requested_unavailable"
    return _decision(
        request,
        selected,
        rejections=rejections,
        fallback=True,
        fallback_reason=f"{requested_id} 不可用（{reason}）",
        now=now,
    )


def _requested_capability(
    candidates: Sequence[RegistryCandidate], request: RouteRequest
) -> ToolCapability | None:
    for candidate in candidates:
        if candidate.entry.entry_id != request.requested_entry_id:
            continue
        return candidate.revision.capability(request.stage)
    return None


def _synthetic(
    request: RouteRequest, reason: RejectionReason, detail: str
) -> CandidateRejection:
    return CandidateRejection(
        entry_id=request.requested_entry_id or "none",
        revision=1,
        reason=reason,
        detail=detail,
    )


# --------------------------------------------------------------------------- 结论


def _rank(item: _Eligible, request: RouteRequest) -> tuple[int, str]:
    """策略优先级降序，稳定 ID 升序决胜。"""

    override = request.priority_overrides.get(item.entry_id)
    priority = item.candidate.entry.priority if override is None else override
    return (-priority, item.entry_id)


def _mark_not_selected(
    eligible: Sequence[_Eligible], selected: _Eligible, rejections: list[CandidateRejection]
) -> None:
    for item in eligible:
        if item.entry_id == selected.entry_id:
            continue
        rejections.append(
            CandidateRejection(
                entry_id=item.entry_id,
                revision=item.candidate.revision.revision,
                reason=RejectionReason.NOT_SELECTED,
                detail="优先级更低或稳定 ID 较大",
            )
        )


def _decision(
    request: RouteRequest,
    item: _Eligible | None,
    *,
    rejections: Sequence[CandidateRejection],
    now: datetime,
    fallback: bool = False,
    fallback_reason: str = "",
    strict: bool = False,
) -> RouteDecision:
    selection = None if item is None else _selection(item, request)
    return RouteDecision(
        stage=request.stage,
        requested_entry_id=request.requested_entry_id,
        selected=selection,
        fallback=fallback,
        fallback_reason=fallback_reason,
        strict=strict,
        params={} if item is None else dict(item.params),
        rejections=tuple(rejections),
        formal_task_id=request.formal_task_id,
        formal_mode=request.formal_mode,
        decided_at=now,
    )


def _selection(item: _Eligible, request: RouteRequest) -> ToolSelection:
    entry = item.candidate.entry
    revision = item.candidate.revision
    capability = item.capability
    task = None
    if request.stage is Stage.FORMAL:
        task = capability.formal_task(request.formal_task_id or "")
    return ToolSelection(
        entry_id=entry.entry_id,
        revision=revision.revision,
        health=item.health,
        signoff=capability.signoff,
        native_report=capability.native_report,
        equivalence_class=capability.equivalence_class,
        entry_kind=entry.kind,
        source_kind=entry.source_kind,
        ecosystem=entry.ecosystem,
        adapter=revision.adapter,
        parser=revision.parser,
        formal_task_id=None if task is None else task.task_id,
        formal_mode=None if task is None else task.mode,
    )


__all__ = ["require_selected", "resolve"]
