"""只读扫描仓库内既有归档，寻找符合 WorkflowReportV2 的真实历史报告。"""
# ruff: noqa: E402 - 直接执行脚本时需要先注入仓库根，再导入 app 模块。
from __future__ import annotations

import argparse
import json
import os
import sys
import zipfile
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pydantic import ValidationError

from app.models.workflow_report_v2 import WorkflowReportV2

MAX_JSON_BYTES = 64 * 1024 * 1024
MAX_ZIP_BYTES = 512 * 1024 * 1024
MAX_ZIP_MEMBERS = 20_000
MAX_ZIP_TOTAL_BYTES = 512 * 1024 * 1024
SCAN_ROOTS = ("artifacts", "runs", "out", "scratch")
PRUNED_DIRS = {
    ".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache",
    ".ruff_cache", ".qoder", ".locks", "wsl.localhost", "chrome-a1",
    "chrome-bench", "chrome-p4a", "chrome-p4a2", "chrome-shot",
}


def _validation_summary(exc: ValidationError) -> dict[str, Any]:
    errors = exc.errors(include_url=False)
    return {
        "error_count": len(errors),
        "errors": [
            {"location": list(error.get("loc", ())), "type": error.get("type")}
            for error in errors[:8]
        ],
    }


def _inspect_report(raw: bytes, *, source: str, container: str | None = None) -> dict[str, Any]:
    item: dict[str, Any] = {
        "source": source,
        "container": container,
        "size_bytes": len(raw),
        "sha256": sha256(raw).hexdigest(),
    }
    try:
        decoded = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        item["status"] = "INVALID_JSON"
        item["error_type"] = type(exc).__name__
        return item
    if not isinstance(decoded, dict):
        item["status"] = "NOT_OBJECT"
        item["json_type"] = type(decoded).__name__
        return item
    item["top_level_keys"] = sorted(str(key) for key in decoded)
    try:
        report = WorkflowReportV2.model_validate(decoded)
    except ValidationError as exc:
        item["status"] = "INVALID_WORKFLOW_REPORT"
        item["validation"] = _validation_summary(exc)
        return item
    except ValueError as exc:
        item["status"] = "INVALID_WORKFLOW_REPORT"
        item["error_type"] = type(exc).__name__
        return item
    item.update({
        "status": "VALID_WORKFLOW_REPORT",
        "run_id": report.run_id,
        "design": report.design,
        "run_status": report.status,
        "verification_package": report.verification_package,
        "stage_count": len(report.stages),
    })
    return item


def _is_candidate_json(path: Path) -> bool:
    name = path.name.lower()
    return name == "workflow_report.json" or (
        "report" in name and (name.endswith(".json") or "_v2_report" in name)
    )


def _walk_files(root: Path):
    for current, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = sorted(
            name for name in dirs
            if name not in PRUNED_DIRS and not name.startswith("dist-backup-")
            and not (Path(current) / name).is_symlink()
        )
        for name in sorted(files):
            path = Path(current) / name
            if path.is_symlink():
                continue
            yield path


def _relative(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def _scan_json_files(roots: list[Path], stats: dict[str, Any], candidates: list[dict[str, Any]]) -> None:
    for root in roots:
        for path in _walk_files(root):
            stats["json_files_seen"] += 1
            if not _is_candidate_json(path):
                continue
            stats["json_candidates_seen"] += 1
            try:
                size = path.stat().st_size
            except OSError as exc:
                stats["json_stat_errors"].append({"path": _relative(path), "error": type(exc).__name__})
                continue
            if size > MAX_JSON_BYTES:
                stats["json_skipped_large"].append({"path": _relative(path), "size_bytes": size})
                continue
            try:
                raw = path.read_bytes()
            except OSError as exc:
                stats["json_read_errors"].append({"path": _relative(path), "error": type(exc).__name__})
                continue
            item = _inspect_report(raw, source=_relative(path))
            if item["status"] == "VALID_WORKFLOW_REPORT":
                candidates.append(item)
            elif item["status"] == "INVALID_WORKFLOW_REPORT":
                stats["invalid_workflow_reports"].append({
                    "path": item["source"],
                    "size_bytes": item["size_bytes"],
                    "sha256": item["sha256"],
                    "validation": item["validation"],
                })


def _safe_member(name: str) -> bool:
    path = Path(name)
    return not path.is_absolute() and ".." not in path.parts


def _scan_zip_files(roots: list[Path], stats: dict[str, Any], candidates: list[dict[str, Any]]) -> None:
    for root in roots:
        for path in _walk_files(root):
            if path.suffix.lower() != ".zip":
                continue
            stats["zip_files_seen"] += 1
            try:
                size = path.stat().st_size
            except OSError as exc:
                stats["zip_stat_errors"].append({"path": _relative(path), "error": type(exc).__name__})
                continue
            if size > MAX_ZIP_BYTES:
                stats["zip_skipped_large"].append({"path": _relative(path), "size_bytes": size})
                continue
            try:
                with zipfile.ZipFile(path) as archive:
                    infos = archive.infolist()
                    stats["zip_members_seen"] += len(infos)
                    if len(infos) > MAX_ZIP_MEMBERS:
                        stats["zip_skipped_member_limit"].append({"path": _relative(path), "members": len(infos)})
                        continue
                    total = sum(int(info.file_size) for info in infos)
                    if total > MAX_ZIP_TOTAL_BYTES:
                        stats["zip_skipped_total_limit"].append({"path": _relative(path), "uncompressed_bytes": total})
                        continue
                    for info in infos:
                        if info.is_dir() or not _safe_member(info.filename):
                            continue
                        member_name = Path(info.filename).name.lower()
                        if member_name != "workflow_report.json" and "_v2_report" not in member_name:
                            continue
                        if info.file_size > MAX_JSON_BYTES:
                            stats["zip_members_skipped_large"].append({
                                "path": _relative(path), "member": info.filename, "size_bytes": info.file_size,
                            })
                            continue
                        raw = archive.read(info)
                        item = _inspect_report(raw, source=info.filename, container=_relative(path))
                        if item["status"] == "VALID_WORKFLOW_REPORT":
                            candidates.append(item)
                        elif item["status"] == "INVALID_WORKFLOW_REPORT":
                            stats["invalid_workflow_reports"].append({
                                "path": item["container"],
                                "member": item["source"],
                                "size_bytes": item["size_bytes"],
                                "sha256": item["sha256"],
                                "validation": item["validation"],
                            })
            except (OSError, zipfile.BadZipFile, RuntimeError) as exc:
                stats["zip_read_errors"].append({"path": _relative(path), "error": type(exc).__name__})


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="写入新的 JSON 证据文件；拒绝覆盖")
    args = parser.parse_args()

    if os.name != "nt":
        os.chdir("/")
    os.chdir(ROOT)
    roots = [ROOT / name for name in SCAN_ROOTS if (ROOT / name).exists()]
    stats: dict[str, Any] = {
        "json_files_seen": 0,
        "json_candidates_seen": 0,
        "zip_files_seen": 0,
        "zip_members_seen": 0,
        "json_stat_errors": [],
        "json_read_errors": [],
        "json_skipped_large": [],
        "zip_stat_errors": [],
        "zip_read_errors": [],
        "zip_skipped_large": [],
        "zip_skipped_member_limit": [],
        "zip_skipped_total_limit": [],
        "zip_members_skipped_large": [],
        "invalid_workflow_reports": [],
    }
    candidates: list[dict[str, Any]] = []
    _scan_json_files(roots, stats, candidates)
    _scan_zip_files(roots, stats, candidates)
    payload = {
        "generated_at": datetime.now(UTC).isoformat(),
        "scan_status": "COMPLETED",
        "history_status": "PASS" if candidates else "BLOCKED",
        "roots": [name for name in SCAN_ROOTS if (ROOT / name).exists()],
        "pruned_dirs": sorted(PRUNED_DIRS),
        "limits": {
            "max_json_bytes": MAX_JSON_BYTES,
            "max_zip_bytes": MAX_ZIP_BYTES,
            "max_zip_members": MAX_ZIP_MEMBERS,
            "max_zip_total_bytes": MAX_ZIP_TOTAL_BYTES,
        },
        "counts": {
            "valid_workflow_reports": len(candidates),
            "invalid_workflow_reports": len(stats["invalid_workflow_reports"]),
            "json_files_seen": stats["json_files_seen"],
            "json_candidates_seen": stats["json_candidates_seen"],
            "zip_files_seen": stats["zip_files_seen"],
            "zip_members_seen": stats["zip_members_seen"],
        },
        "eligible_candidates": candidates,
        "scan": {key: value for key, value in stats.items() if key != "invalid_workflow_reports"},
        "invalid_workflow_reports": stats["invalid_workflow_reports"],
        "safety": {
            "read_only": True,
            "archive_extracted": False,
            "database_written": False,
            "bucket_written": False,
            "historical_bytes_rewritten": False,
            "executor_started": False,
            "external_network_used": False,
            "credentials_recorded": False,
        },
    }
    if args.output is not None:
        with args.output.open("x", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
        print(json.dumps({
            "scan_status": payload["scan_status"],
            "history_status": payload["history_status"],
            "output": str(args.output),
            "counts": payload["counts"],
            "eligible_candidates": candidates,
        }, ensure_ascii=False, indent=2))
    else:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
