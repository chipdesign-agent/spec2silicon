"""只读、有界的历史证据包：失败用于诊断，成功原生报告用于评价。"""

from __future__ import annotations

import json
from collections.abc import Callable

from app.errors import ArtifactIntegrityError, InvalidRequestError, ResourceNotFoundError
from app.models.artifacts import ArtifactRef
from app.models.rtl_bundle import text_bundle_digest
from app.persistence.orfs_run_store import OrfsRunRecord
from app.security.redaction import redact_locations
from app.tools.eda.orfs_exploration import _observation
from app.tools.eda.physical_optimization_evaluation import Observation


class PhysicalEvidenceReader:
    def __init__(self, load: Callable[[str], OrfsRunRecord | None], read: Callable[[ArtifactRef], bytes]) -> None:
        self.load, self.read = load, read

    def observation(self, run: OrfsRunRecord) -> Observation:
        base = dict(
            run_id=run.run_id, revision_id=run.revision_id, status=run.status, reason=redact_locations(run.reason or "")
        )
        if run.status != "succeeded":
            return Observation(**base)
        obs, identity, image = _observation(run, self.read)
        # 严格 cohort 含 RTL/Revision，跨版本只用于诊断，不冒充同条件对照。
        return Observation(
            **base,
            ppa=obs.ppa,
            route_drc=obs.route_drc_violations,
            elapsed_seconds=obs.elapsed_seconds,
            report_checksum=obs.report_checksum,
            comparison_key=text_bundle_digest({"identity": identity, "image": image}) if image else None,
        )

    def frozen(self, run: OrfsRunRecord) -> dict:
        report = run.report
        params = run.params
        ref = ArtifactRef.model_validate(params["rtl_ref"])
        data = self.read(ref)
        if len(data) > 256 * 1024:
            raise InvalidRequestError("ORFS 仅支持 256 KiB 内的单文件 RTL")
        native = None
        if report and "request" in report.artifacts:
            native = json.loads(self.read(report.artifacts["request"]))
            if not isinstance(native, dict):
                raise ArtifactIntegrityError("ORFS 原生请求无效")
            for key in ("top", "platform", "clock_port", "clock_period_ns", "core_utilization"):
                if native.get(key) != params.get(key):
                    raise ArtifactIntegrityError("ORFS 原生请求与参数不同")
        image = (native or {}).get("sandbox_image") or params.get("expected_image")
        resources = (native or {}).get("sandbox_resources") or params.get("expected_resources")
        return {
            "revision_id": run.revision_id,
            "rtl_ref": ref.model_dump(mode="json"),
            "rtl_path": params.get("rtl_path"),
            "top": run.top_module,
            "platform": run.platform,
            "clock_port": params.get("clock_port"),
            "clock_period_ns": params.get("clock_period_ns"),
            "core_utilization": params.get("core_utilization"),
            "timeout_s": params.get("timeout_s"),
            "image": image,
            "resources": resources,
            "request_checksum": report.artifacts["request"].checksum if native else None,
            "sdc_checksum": report.artifacts["constraint.sdc"].checksum
            if report and "constraint.sdc" in report.artifacts
            else None,
        }

    def collect(self, *, design_id: str, baseline_id: str, history: tuple[str, ...], include_rtl: bool) -> dict:
        records = []
        for run_id in dict.fromkeys((baseline_id, *history)):
            run = self.load(run_id)
            if run is None or run.design_id != design_id:
                raise ResourceNotFoundError("当前设计不存在所选物理运行")
            facts = self.observation(run)
            logs = []
            for name, ref in run.report.artifacts.items() if run.report else ():
                if (name.endswith((".log", ".rpt")) or "execution" in name) and len(logs) < 3:
                    data = self.read(ref)
                    if len(data) > 4 * 1024 * 1024:
                        logs.append(
                            {
                                "id": f"{run_id}:{name}",
                                "ref": ref.model_dump(mode="json"),
                                "excerpt": "",
                                "truncated": True,
                            }
                        )
                        continue
                    lines = data.decode("utf-8", errors="replace").splitlines()
                    selected = [
                        (i + 1, line)
                        for i, line in enumerate(lines)
                        if any(
                            word in line.lower() for word in ("error", "failed", "slack", "oom", "timeout", "unmapped")
                        )
                    ][:20]
                    logs.append(
                        {
                            "id": f"{run_id}:{name}",
                            "ref": ref.model_dump(mode="json"),
                            "lines": [{"line": i, "text": redact_locations(text)[:300]} for i, text in selected],
                            "truncated": len(lines) > 20,
                        }
                    )
            records.append({"id": run_id, "observation": facts.model_dump(mode="json"), "logs": logs})
        baseline = self.load(baseline_id)
        assert baseline is not None
        frozen = self.frozen(baseline)
        source = None
        if include_rtl:
            data = self.read(ArtifactRef.model_validate(frozen["rtl_ref"]))
            source = {
                "path": frozen["rtl_path"],
                "checksum": frozen["rtl_ref"]["checksum"],
                "text": data[:12000].decode("utf-8", errors="strict"),
                "truncated": len(data) > 12000,
            }
        return {
            "schema": "physical-evidence-v1",
            "baseline_run_id": baseline_id,
            "frozen": frozen,
            "runs": records,
            "rtl": source,
            "signoff": False,
        }


def evidence_ids(evidence: dict) -> set[str]:
    return {row["id"] for row in evidence["runs"]} | {log["id"] for row in evidence["runs"] for log in row["logs"]}
