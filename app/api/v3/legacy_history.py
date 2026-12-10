"""旧 v2 历史归档只读适配；不导入旧 Runner、图、导出执行或回归执行链。"""
from __future__ import annotations

import json
from io import BytesIO
from pathlib import PurePosixPath
from zipfile import BadZipFile, ZipFile

from app.api.v3.compat_v2_schemas import ApiRunStatusV2, ArtifactSummaryV2, RunDetailV2
from app.errors import ArtifactIntegrityError, ArtifactNotFoundError
from app.models.artifacts import ArtifactRef
from app.models.design_snapshot import artifact_identity
from app.models.enums import ArtifactKind, Verdict
from app.models.workflow_report_v2 import WorkflowReportV2
from app.persistence.run_store import ArchivedV2Run
from app.security.archive_visibility import (
    MAX_EXPORT_TOTAL_BYTES,
    ArchivedV2Evidence,
    archive_provenance,
    hidden_member_reason,
)
from app.security.public_view import (
    public_environment,
    public_errors,
    public_failure_reason,
    public_isolation,
)
from app.security.scope import ResourceScope
from app.storage.artifact_store import ArtifactStore
from app.workflow.unified.evidence import StagePublication
from app.workflow.unified.models import LogicalRun, StageState


class ArchivedV2Read:
    """读取回填固定的报告及其公开同 Run 引用，不启动或装配执行器。"""

    def __init__(self, artifacts: ArtifactStore) -> None:
        self._artifacts = artifacts

    def read(self, ref: ArtifactRef) -> bytes:
        index = self._artifacts.index
        if index is not None:
            indexed = index.get(ref.run_id, ref.name, ref.version)
            if indexed is None or artifact_identity(indexed) != artifact_identity(ref):
                raise ArtifactIntegrityError("历史对象与已固定版本的索引不一致")
        raw = self._artifacts.read_authoritative_bytes(ref)
        if len(raw) != ref.size_bytes:
            raise ArtifactIntegrityError("历史对象体积与已固定引用不符")
        return raw

    def evidence(self, archive: ArchivedV2Run) -> ArchivedV2Evidence | None:
        if archive.evidence_invalid or archive.record.report_ref is None:
            return None
        try:
            ref = ArtifactRef.model_validate(archive.record.report_ref)
            if ref.run_id != archive.record.run_id or ref.kind is not ArtifactKind.REPORT:
                raise ValueError("历史报告引用不属于该 Run")
            raw = self.read(ref)
            report = WorkflowReportV2.model_validate_json(raw)
            if report.run_id != archive.record.run_id or report.design != archive.record.design:
                raise ValueError("历史报告身份与归档不一致")
        except ValueError as exc:
            raise ArtifactIntegrityError("历史报告结构或身份不合法") from exc
        return ArchivedV2Evidence(ref, raw, report)

    def download(self, archive: ArchivedV2Run, *, name: str, version: int | None) -> tuple[ArtifactRef, bytes]:
        evidence = self.evidence(archive)
        refs = () if evidence is None else evidence.public_refs()
        matches = [ref for ref in refs if ref.name == name and (version is None or ref.version == version)]
        if len(matches) != 1:
            raise ArtifactNotFoundError("没有唯一的公开归档版本，请指定确切版本")
        ref, = matches
        return ref, evidence.raw if evidence is not None and ref == evidence.ref else self.read(ref)

    def export(self, archive: ArchivedV2Run, *, version: int | None) -> tuple[ArtifactRef, bytes, str]:
        """只下载已经归档且可公开的 ZIP，不重新从当前仓库打包。"""
        evidence = self.evidence(archive)
        if evidence is None or not evidence.original_public:
            raise ArtifactNotFoundError("没有可公开的原始 ZIP 归档")
        record = archive.record
        refs = self._artifacts.versions(record.run_id, f"{record.design}_v2_export")
        refs = [ref for ref in refs if ref.kind is ArtifactKind.REPORT and ref.media_type == "application/zip"
                and (version is None or ref.version == version)]
        if len(refs) != 1:
            raise ArtifactNotFoundError("没有唯一的 ZIP 归档，请指定确切版本")
        ref, = refs
        if ref.size_bytes > MAX_EXPORT_TOTAL_BYTES:
            raise ArtifactIntegrityError("历史 ZIP 超出读取预算")
        raw = self.read(ref)
        try:
            with ZipFile(BytesIO(raw)) as bundle:
                names = bundle.namelist()
                if len(names) != len(set(names)) or any(
                    name.startswith("/") or "\\" in name or ".." in PurePosixPath(name).parts
                    or hidden_member_reason(name.lower()) is not None
                    or name.lower().endswith(("base_workflow_report.json", "dependency_manifest.json"))
                    for name in names
                ):
                    raise ValueError("ZIP 成员路径或可见性不符合归档读取要求")
                manifest_file = bundle.getinfo("manifest.json")
                report_file = bundle.getinfo("reports/workflow_report.json")
                if manifest_file.file_size > 2 * 1024 * 1024 or report_file.file_size != len(evidence.raw):
                    raise ValueError("ZIP 清单或报告体积不符")
                manifest = json.loads(bundle.read(manifest_file))
                report_ref = manifest["report_artifact"]
                package = manifest["package"]
                if (manifest["run_id"] != record.run_id or manifest["design"] != record.design
                        or manifest["hidden_tests_included"] is not False or manifest["signoff"] is not False
                        or manifest.get("resumed_from") is not None or package not in {"diagnostic", "verified"}
                        or any(report_ref[key] != getattr(evidence.ref, key)
                               for key in ("name", "version", "checksum", "uri"))
                        or bundle.read(report_file) != evidence.raw):
                    raise ValueError("ZIP 没有引用该 Run 的原报告版本")
        except (BadZipFile, KeyError, TypeError, ValueError, RuntimeError) as exc:
            raise ArtifactIntegrityError("历史 ZIP 不能与原报告或公开归档合同对账") from exc
        return ref, raw, package

    def detail(self, archive: ArchivedV2Run) -> RunDetailV2:
        record = archive.record
        evidence = self.evidence(archive)
        refs = () if evidence is None else evidence.public_refs()
        errors = tuple(item for item in record.errors if item.get("stage") not in {"hidden", "mutation", "debug"}
                       and (not isinstance(item.get("context"), dict)
                            or item["context"].get("visibility") != "hidden"))
        return RunDetailV2(
            run_id=record.run_id, design=record.design, status=record.status,  # type: ignore[arg-type]
            submitted_at=record.submitted_at, started_at=record.started_at, finished_at=record.finished_at,
            isolation=public_isolation(record.isolation), environment=public_environment(record.environment),
            counts=record.counts, reason=public_failure_reason(errors), errors=public_errors(errors),
            provenance_status=archive_provenance(archive.classification), archive_classification=archive.classification,
            report=None if evidence is None else evidence.public_report(),
            report_artifact=None if evidence is None or not evidence.original_public
            else ArtifactSummaryV2.from_ref(evidence.ref),
            artifact_count=len(refs), artifacts=[ArtifactSummaryV2.from_ref(ref) for ref in refs],
        )


def unified_report_view(run: LogicalRun, raw: bytes, *, status: ApiRunStatusV2, design: str) -> dict | None:
    """V2 JSON 视图来自已发布的当前证据；无历史 V2 工作流报告 Artifact。"""
    try:
        manifest = json.loads(raw)
        if manifest.get("schema_version") != 2:
            return None
        identity = manifest["run"]
        if (run.manifest is None or manifest["generation"] != run.manifest.version
                or manifest["state"] != run.state or identity["run_id"] != run.run_id
                or identity["design_revision_id"] != run.design_revision_id
                or identity["snapshot_hash"] != run.snapshot_hash
                or ResourceScope.model_validate(identity["scope"]) != run.scope):
            raise ValueError("Run Manifest 不属于当前固定输入")
        summaries = []
        verdicts: list[Verdict] = []
        seen: set[str] = set()
        for stage in manifest["stages"]:
            stage_id, state = stage["stage_id"], StageState(stage["state"])
            if stage_id in seen:
                raise ValueError("Manifest 的阶段重复")
            seen.add(stage_id)
            summary = {"stage": stage_id, "status": state}
            if stage["publication"] is not None:
                publication = StagePublication.model_validate(stage["publication"])
                if (publication.stage_id != stage_id or publication.attempt.scope != run.scope
                        or publication.attempt.run_id != run.run_id or publication.snapshot_hash != run.snapshot_hash
                        or publication.outcome != state):
                    raise ValueError("阶段发布身份与 Run 不一致")
                if (simulation := publication.simulation) is not None:
                    verdicts.append(simulation.verdict)
                    summary["simulation"] = {
                        **simulation.counts.model_dump(mode="json"), "expected_tests": simulation.expected_tests,
                    }
            summaries.append(summary)
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        raise ArtifactIntegrityError("Run Manifest 无法投影为报告") from exc
    simulation_status = "UNKNOWN"
    if Verdict.FAIL in verdicts:
        simulation_status = "FAILED"
    elif verdicts and all(verdict is Verdict.PASS for verdict in verdicts):
        simulation_status = "PASSED"
    return {"report_type": "unified_manifest_projection", "run_id": run.run_id, "design": design,
            "status": status, "simulation_status": simulation_status, "signoff": False, "stages": summaries}


__all__ = ["ArchivedV2Read", "unified_report_view"]
