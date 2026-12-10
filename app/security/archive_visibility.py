"""历史归档的公开可见性规则；不导入旧 Runner、图或导出执行链。"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Literal

from app.models.artifacts import ArtifactRef
from app.models.workflow_report_v2 import WorkflowReportV2
from app.security.public_view import public_report

#: 历史 ZIP 读取预算；与旧导出常量保持同一数值。
MAX_EXPORT_TOTAL_BYTES = 256 * 1024 * 1024


def hidden_member_reason(name: str) -> str | None:
    """归档成员命中隐藏测试路径规则时返回原因；导出与历史 ZIP 读取共用同一判定。"""

    normalized = name.replace("\\", "/")
    if "verification_hidden" in normalized.split("/"):
        return "位于 verification_hidden 目录"
    if normalized.rsplit("/", 1)[-1].endswith("_hidden_test.py"):
        return "文件名为隐藏测试"
    return None


def archive_provenance(classification: str | None) -> Literal["revision", "legacy", "legacy/unbound"]:
    if classification is None or classification == "verified_bound":
        return "revision"
    return "legacy/unbound" if classification == "legacy/unbound" else "legacy"


@dataclass(frozen=True)
class ArchivedV2Evidence:
    ref: ArtifactRef
    raw: bytes
    report: WorkflowReportV2

    @property
    def original_public(self) -> bool:
        return (self.report.resumed_from is None and self.report.dependency_manifest is None
                and all(stage.stage not in {"hidden", "mutation", "debug"} for stage in self.report.stages))

    def public_report(self) -> dict:
        payload = json.loads(self.raw)
        for stage in payload.get("stages", []):
            if stage["stage"] in {"hidden", "mutation", "debug"}:
                for key in tuple(stage):
                    if key not in {"stage", "status", "attempt"}:
                        stage.pop(key)
        return public_report(payload) or {}

    def public_refs(self) -> tuple[ArtifactRef, ...]:
        report = self.report
        candidates = [report.rtl, report.specification]
        if self.original_public:
            candidates.append(self.ref)
        if report.rtl_bundle is not None:
            candidates.extend(item.artifact for item in report.rtl_bundle.files)
        for stage in report.stages:
            if stage.stage not in {"lint", "visible", "formal", "synth", "schematic", "backend"}:
                continue
            candidates.extend(stage.artifacts)
            if stage.simulation is not None:
                for suite in (stage.simulation, *stage.simulation.additional_suites):
                    candidates.extend((suite.results_xml, suite.waveform, suite.failure_window,
                                       suite.functional_coverage))
        return tuple(dict.fromkeys(ref for ref in candidates if ref is not None and ref.run_id == report.run_id))


__all__ = [
    "ArchivedV2Evidence", "MAX_EXPORT_TOTAL_BYTES", "archive_provenance", "hidden_member_reason",
]
