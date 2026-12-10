"""只读核验本地真实 v2 历史 Run 的报告、Artifact 字节、meta 与原生 XML。"""
# ruff: noqa: E402 - 直接执行脚本时需要先注入仓库根，再导入 app 模块。
from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Iterator
from contextlib import suppress
from hashlib import sha256
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pydantic import ValidationError

from app.models.artifacts import ArtifactRef
from app.models.workflow_report_v2 import WorkflowReportV2
from app.tools.eda.results_xml import assess_results_bytes

MAX_ARTIFACT_BYTES = 64 * 1024 * 1024
REF_KEYS = {
    "run_id", "name", "version", "filename", "checksum", "size_bytes",
    "media_type", "kind",
}


def _iter_refs(value: Any, location: str = "$") -> Iterator[tuple[str, ArtifactRef]]:
    if isinstance(value, dict):
        if set(value) >= REF_KEYS:
            with suppress(ValidationError):
                yield location, ArtifactRef.model_validate(value)
            return
        for key, child in value.items():
            yield from _iter_refs(child, f"{location}.{key}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _iter_refs(child, f"{location}[{index}]")


def _find_report(run_dir: Path) -> Path | None:
    candidates = sorted(run_dir.glob("*_v2_report/v*/workflow_report.json"))
    if not candidates:
        candidates = sorted(run_dir.glob("*_v2_report/v*/report.json"))
    if not candidates:
        return None
    return candidates[-1]


def _verify_file(root: Path, ref: ArtifactRef) -> dict[str, Any]:
    path = root / Path(ref.relative_path)
    item: dict[str, Any] = {
        "uri": ref.uri,
        "path": path.relative_to(root).as_posix(),
        "size_bytes": ref.size_bytes,
        "checksum": ref.checksum,
    }
    if path.is_symlink():
        item["status"] = "UNSAFE_SYMLINK"
        return item
    if not path.is_file():
        item["status"] = "MISSING"
        return item
    size = path.stat().st_size
    if size > MAX_ARTIFACT_BYTES:
        item["status"] = "TOO_LARGE"
        item["actual_size_bytes"] = size
        return item
    raw = path.read_bytes()
    digest = "sha256:" + sha256(raw).hexdigest()
    item["actual_size_bytes"] = len(raw)
    item["actual_checksum"] = digest
    if len(raw) != ref.size_bytes or digest != ref.checksum:
        item["status"] = "BYTES_MISMATCH"
        return item
    meta_path = path.parent / "meta.json"
    if not meta_path.is_file():
        item["status"] = "BYTES_OK_META_MISSING"
        return item
    try:
        meta = ArtifactRef.from_manifest(json.loads(meta_path.read_text(encoding="utf-8")))
    except (OSError, ValueError, ValidationError) as exc:
        item["status"] = "META_INVALID"
        item["error_type"] = type(exc).__name__
        return item
    comparable = ("run_id", "name", "version", "filename", "checksum", "size_bytes", "media_type", "kind")
    if any(getattr(meta, key) != getattr(ref, key) for key in comparable):
        item["status"] = "META_MISMATCH"
        return item
    item["status"] = "OK"
    return item


def _inventory(run_dir: Path) -> list[ArtifactRef]:
    refs: dict[tuple[str, int, str], ArtifactRef] = {}
    for meta_path in sorted(run_dir.glob("*/v*/meta.json")):
        meta = ArtifactRef.from_manifest(json.loads(meta_path.read_text(encoding="utf-8")))
        refs[(meta.run_id, meta.version, meta.name)] = meta
    return list(refs.values())


def _xml_evidence(root: Path, report: WorkflowReportV2) -> list[dict[str, Any]]:
    evidence: list[dict[str, Any]] = []
    for stage in report.stages:
        simulation = stage.simulation
        if simulation is None:
            continue
        path = root / Path(simulation.results_xml.relative_path)
        if not path.is_file():
            evidence.append({
                "stage": stage.stage,
                "status": stage.status,
                "results_xml": simulation.results_xml.uri,
                "counts": None,
                "verdict": "MISSING",
                "matches_report": False,
            })
            continue
        raw = path.read_bytes()
        assessment = assess_results_bytes(raw, expected_tests=simulation.expected_tests)
        counts = assessment.counts
        evidence.append({
            "stage": stage.stage,
            "status": stage.status,
            "results_xml": simulation.results_xml.uri,
            "counts": counts.model_dump(),
            "verdict": assessment.verdict.value,
            "matches_report": (
                counts.tests == simulation.tests
                and counts.failures == simulation.failures
                and counts.skipped == simulation.skipped
            ),
        })
    return evidence


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--artifact-root", type=Path, default=ROOT / "artifacts")
    parser.add_argument("--output", type=Path, required=True, help="写入新的 JSON 证据文件；拒绝覆盖")
    args = parser.parse_args()

    if os.name != "nt":
        os.chdir("/")
    os.chdir(ROOT)
    root = args.artifact_root.resolve()
    run_dir = root / args.run_id
    payload: dict[str, Any] = {
        "run_id": args.run_id,
        "artifact_root": str(root),
        "safety": {
            "read_only": True,
            "database_written": False,
            "bucket_written": False,
            "historical_bytes_rewritten": False,
            "executor_started": False,
            "external_network_used": False,
            "credentials_recorded": False,
        },
    }
    if not run_dir.is_dir():
        payload.update(status="BLOCKED", reasons=["RUN_DIRECTORY_MISSING"])
    else:
        report_path = _find_report(run_dir)
        if report_path is None:
            payload.update(status="BLOCKED", reasons=["WORKFLOW_REPORT_MISSING"])
        else:
            raw_report = report_path.read_bytes()
            report = WorkflowReportV2.model_validate_json(raw_report)
            payload["report"] = {
                "path": report_path.relative_to(root).as_posix(),
                "sha256": "sha256:" + sha256(raw_report).hexdigest(),
                "size_bytes": len(raw_report),
                "run_id": report.run_id,
                "design": report.design,
                "status": report.status,
                "simulation_status": report.simulation_status,
                "stage_count": len(report.stages),
            }
            refs = {ref.uri: ref for _, ref in _iter_refs(report.model_dump(mode="json"))}
            inventory = _inventory(run_dir)
            for ref in inventory:
                refs[ref.uri] = ref
            checks = [_verify_file(root, ref) for ref in refs.values()]
            xml = _xml_evidence(root, report)
            reasons: list[str] = []
            if report.run_id != args.run_id:
                reasons.append("REPORT_RUN_ID_MISMATCH")
            if any(check["status"] != "OK" for check in checks):
                reasons.append("ARTIFACT_BYTES_OR_META_INVALID")
            if any(ref.run_id != args.run_id for ref in refs.values()):
                reasons.append("FOREIGN_RUN_REFERENCE")
            if any(not item["matches_report"] for item in xml):
                reasons.append("RESULTS_XML_COUNTS_MISMATCH")
            if report.status == "PASSED" and any(
                item.get("verdict") != "PASS" for item in xml
            ):
                reasons.append("PASSED_REPORT_WITHOUT_PASSING_XML")
            payload.update({
                "status": "ELIGIBLE" if not reasons else "BLOCKED",
                "reasons": reasons,
                "artifact_count": len(checks),
                "artifact_bytes": sum(int(check["size_bytes"]) for check in checks),
                "artifacts": checks,
                "results_xml": xml,
            })
    with args.output.open("x", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    print(json.dumps({
        "status": payload["status"],
        "run_id": args.run_id,
        "reasons": payload.get("reasons", []),
        "artifact_count": payload.get("artifact_count"),
        "artifact_bytes": payload.get("artifact_bytes"),
        "results_xml": payload.get("results_xml", []),
        "output": str(args.output),
    }, ensure_ascii=False, indent=2))
    return 0 if payload["status"] == "ELIGIBLE" else 2


if __name__ == "__main__":
    raise SystemExit(main())
