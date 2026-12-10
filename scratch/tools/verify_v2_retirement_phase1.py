"""旧 v2 退役阶段 1 的只读验收：导入隔离、模型合同与历史 ZIP 字节。"""
from __future__ import annotations

import hashlib
import json
import sys
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from app.api.v3 import app as v3_app
from app.api.v3.legacy_history import ArchivedV2Read
from app.errors import ArtifactIntegrityError
from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind
from app.models.run_record import RunRecord
from app.models.workflow_dependencies import DependencyManifest as NeutralDependencyManifest
from app.models.workflow_report_v2 import WorkflowOptionsV2, WorkflowReportV2
from app.persistence.run_store import ArchivedV2Run
from app.storage.artifact_store import ArtifactStore

ROOT = Path(__file__).resolve().parents[2]
FORBIDDEN = (
    "app.api.v2.app",
    "app.api.v2.runner",
    "app.workflow.v2.graph",
    "app.workflow.v2.nodes",
    "app.workflow.v2.services",
    "app.workflow.v2.simulation",
    "app.workflow.v2.regression",
)


def _zip_bytes(report_raw: bytes, report_ref: ArtifactRef, *, hidden: bool = False) -> bytes:
    manifest = {
        "run_id": report_ref.run_id,
        "design": "fifo",
        "package": "diagnostic",
        "hidden_tests_included": False,
        "signoff": False,
        "resumed_from": None,
        "report_artifact": {
            key: getattr(report_ref, key) for key in ("name", "version", "checksum", "uri")
        },
    }
    buffer = BytesIO()
    with ZipFile(buffer, "w", compression=ZIP_DEFLATED) as bundle:
        bundle.writestr("manifest.json", json.dumps(manifest, sort_keys=True))
        bundle.writestr("reports/workflow_report.json", report_raw)
        bundle.writestr("reports/summary.txt", "fixture")
        if hidden:
            bundle.writestr("verification_hidden/private.py", "private")
    return buffer.getvalue()


def main() -> int:
    assert callable(v3_app.create_v3_app)
    loaded = [name for name in sys.modules if name.startswith(FORBIDDEN)]
    assert not loaded, loaded

    from app.workflow.v2.dependencies import DependencyManifest as LegacyDependencyManifest
    from app.workflow.v2.schemas import WorkflowReportV2 as LegacyWorkflowReportV2

    assert LegacyWorkflowReportV2 is WorkflowReportV2
    assert LegacyDependencyManifest is NeutralDependencyManifest

    with TemporaryDirectory(prefix="v2-retirement-phase1-") as temporary:
        store = ArtifactStore(temporary)
        request = store.put_json(run_id="legacy", name="request", payload={"fixture": True})
        report = WorkflowReportV2(
            run_id="legacy",
            design="fifo",
            status="BLOCKED",
            options=WorkflowOptionsV2(),
            request=request,
        )
        assert WorkflowReportV2.model_validate_json(report.model_dump_json()) == report
        report_raw = report.model_dump_json(indent=2).encode()
        report_ref = store.put_bytes(
            run_id="legacy",
            name="report",
            data=report_raw,
            kind=ArtifactKind.REPORT,
            media_type="application/json",
            filename="report.json",
        )
        archive = ArchivedV2Run(
            RunRecord(
                "legacy",
                "fifo",
                "BLOCKED",
                {},
                datetime.now(UTC),
                report_ref=report_ref.model_dump(mode="json"),
            ),
            "verified_bound",
            False,
        )
        reader = ArchivedV2Read(store)
        original = _zip_bytes(report_raw, report_ref)
        zip_ref = store.put_bytes(
            run_id="legacy",
            name="fifo_v2_export",
            data=original,
            kind=ArtifactKind.REPORT,
            media_type="application/zip",
            filename="fifo_v2_export.zip",
        )
        exported_ref, exported, package = reader.export(archive, version=zip_ref.version)
        assert exported_ref == zip_ref and exported == original and package == "diagnostic"

        hidden = _zip_bytes(report_raw, report_ref, hidden=True)
        hidden_ref = store.put_bytes(
            run_id="legacy",
            name="fifo_v2_export",
            data=hidden,
            kind=ArtifactKind.REPORT,
            media_type="application/zip",
            filename="fifo_v2_export.zip",
        )
        try:
            reader.export(archive, version=hidden_ref.version)
        except ArtifactIntegrityError:
            pass
        else:
            raise AssertionError("隐藏证据 ZIP 未被拒绝")

    from scripts.read_v2_history import _build_parser

    parser = _build_parser()
    for command in ("run", "ladder", "serve"):
        try:
            parser.parse_args([command])
        except SystemExit as exc:
            assert exc.code == 2
        else:
            raise AssertionError(f"只读 CLI 不应提供 {command}")

    evidence = {
        "status": "PASS",
        "v3_old_execution_imports": loaded,
        "report_model_identity": LegacyWorkflowReportV2 is WorkflowReportV2,
        "dependency_model_identity": LegacyDependencyManifest is NeutralDependencyManifest,
        "report_json_roundtrip": True,
        "zip_sha256": hashlib.sha256(original).hexdigest(),
        "zip_bytes": len(original),
        "zip_byte_identity": exported == original,
        "hidden_zip_rejected": True,
        "read_only_cli_commands": ["report", "artifact", "export"],
    }
    output = ROOT / "scratch" / "v2-retirement-phase1-verification.json"
    output.write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(evidence, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
