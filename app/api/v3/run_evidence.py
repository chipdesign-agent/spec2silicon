"""已归档 run 证据的读取（v3 路由共用）。

Canvas 与 Regression Diff 都需要"从 run 的 Artifact 清单里找唯一一份 v2 报告"。
这里只做读取与身份校验；**不**构造任何设计输入（revision/manifest），避免把
"结果证据"与"输入比较"混在一条数据路径上。
"""

from __future__ import annotations

from app.errors import ConflictError, ResourceNotFoundError, ResultEvidenceError
from app.models.enums import ArtifactKind
from app.models.workflow_dependencies import DependencyManifest
from app.models.workflow_report_v2 import WorkflowReportV2
from app.storage.scoped import ScopedArtifactRef, ScopedArtifactStore

REPORT_SUFFIX = "_v2_report"


def load_report(scoped: ScopedArtifactStore) -> WorkflowReportV2:
    """取该 attempt 下唯一的 v2 报告；多份即冲突，零份即 404。"""

    candidates = [
        ref.inner
        for ref in scoped.manifest()
        if ref.inner.kind is ArtifactKind.REPORT and ref.inner.name.endswith(REPORT_SUFFIX)
    ]
    if not candidates:
        raise ResourceNotFoundError("该 run 没有已归档报告", run_id=scoped.run_id)
    names = {ref.name for ref in candidates}
    if len(names) > 1:
        raise ConflictError(
            "该 run 存在多份设计报告，无法确定结论",
            run_id=scoped.run_id,
            names=sorted(names),
        )
    latest = max(candidates, key=lambda ref: ref.version)
    raw = scoped.read_authoritative_bytes(
        ScopedArtifactRef(scope=scoped.scope, attempt=scoped.attempt, inner=latest)
    )
    try:
        report = WorkflowReportV2.model_validate_json(raw)
    except ValueError as exc:
        raise ResultEvidenceError("归档报告无法解析", run_id=scoped.run_id) from exc
    if report.run_id != scoped.run_id:
        raise ConflictError("归档报告的 run_id 与命名空间不一致", expected=scoped.run_id)
    return report


def load_dependency(
    scoped: ScopedArtifactStore, report: WorkflowReportV2
) -> DependencyManifest | None:
    """读取依赖清单（可能不存在）；与报告设计名不一致即证据失效。"""

    if report.dependency_manifest is None:
        return None
    raw = scoped.read_authoritative_bytes(
        ScopedArtifactRef(
            scope=scoped.scope, attempt=scoped.attempt, inner=report.dependency_manifest
        )
    )
    try:
        manifest = DependencyManifest.model_validate_json(raw)
    except ValueError as exc:
        raise ResultEvidenceError("归档依赖清单无法解析", run_id=scoped.run_id) from exc
    if manifest.design != report.design:
        raise ResultEvidenceError(
            "归档依赖清单与报告设计不一致", run_id=scoped.run_id, design=report.design
        )
    return manifest


__all__ = ["REPORT_SUFFIX", "load_dependency", "load_report"]
