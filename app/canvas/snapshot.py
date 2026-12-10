"""从已归档 v2 报告重建 Canvas 输入（F 批）。

Canvas 只读服务端归档报告与工程清单，不接受客户端提交的文件、断言或证据
归属；本模块只做字段搬运与身份归一化，不做 IO 与授权。
"""

from __future__ import annotations

from app.canvas.anchors import digest
from app.canvas.models import BundleFileView, RunSnapshot, StageSnapshot
from app.models.workflow_report_v2 import WorkflowReportV2


def snapshot_from_report(
    report: WorkflowReportV2, *, isolation: str = "unknown"
) -> RunSnapshot:
    """把报告收敛成 Canvas 需要的身份、结论与文件清单。"""

    bundle = report.rtl_bundle
    stages = tuple(
        StageSnapshot(
            stage=item.stage,
            status=item.status,
            attempt=item.attempt,
            bundle_digest=item.bundle_digest,
            rtl_checksum=item.rtl_checksum,
            reason_code=item.reason_code,
            artifacts=item.artifacts,
            source_locations=item.source_locations,
            formal_tasks=item.formal_tasks,
            has_eda_evidence=item.eda is not None,
        )
        for item in report.stages
    )
    bundle_files = (
        ()
        if bundle is None
        else tuple(
            BundleFileView(path=item.path, role=item.role, artifact=item.artifact)
            for item in bundle.files
        )
    )
    return RunSnapshot(
        run_id=report.run_id,
        design=report.design,
        specification_digest=(
            None if report.specification is None else report.specification.checksum
        ),
        entry_file=None if bundle is None else bundle.entry_file,
        bundle_digest=None if bundle is None else bundle.digest,
        rtl_checksum=None if report.rtl is None else report.rtl.checksum,
        bundle_files=bundle_files,
        required_stages=report.options.required_stages(),
        enabled_eda_stages=report.options.enabled_eda_stages(),
        stages=stages,
        dependency_manifest=report.dependency_manifest,
        options_digest=digest(report.options.model_dump(mode="json")),
        isolation=isolation,
        resumed_from_run_id=(
            None if report.resumed_from is None else report.resumed_from.base_run_id
        ),
    )


__all__ = ["snapshot_from_report"]
