from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.runtime.workspace import RUN_PATTERN, clean_scratch  # noqa: E402

MANIFEST = ROOT / "scratch" / "cleanup-dryrun.json"
RESULT = ROOT / "scratch" / "cleanup-apply-result.json"
EXPECTED_SHA256 = "C4BFB18AA7B9EA4A91F930FE9286A596322012882FA4CB68D7E84280DB634F67"
APPROVED_BATCH = "2026-11-20-simulation"
EXPECTED_COUNT = 620


def load_approval() -> tuple[dict, list[str], list[dict]]:
    raw = MANIFEST.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest.lower() != EXPECTED_SHA256.lower():
        raise RuntimeError(f"批准清单 SHA-256 不匹配: {digest}")
    payload = json.loads(raw)
    if payload.get("dry_run") is not True or payload.get("deleted") is not False:
        raise RuntimeError("批准清单必须来自未删除的 dry-run")
    batches = [item for item in payload["approval_batches"] if item["batch"] == APPROVED_BATCH]
    if len(batches) != 1:
        raise RuntimeError("批准批次不唯一")
    batch = batches[0]
    run_ids = batch["run_ids"]
    if len(run_ids) != EXPECTED_COUNT or batch["count"] != EXPECTED_COUNT:
        raise RuntimeError("批准批次数量不是 620")
    if len(set(run_ids)) != len(run_ids):
        raise RuntimeError("批准批次包含重复 run_id")
    if any(not RUN_PATTERN.fullmatch(run_id) for run_id in run_ids):
        raise RuntimeError("批准批次包含非法 run_id")
    candidates = {item["run_id"]: item for item in payload["candidates"]}
    selected = [candidates[run_id] for run_id in run_ids]
    if any(item["kind"] != "simulation" for item in selected):
        raise RuntimeError("批准批次包含非 simulation 工作区")
    if any(not item["finished_at"].startswith("2026-11-20T") for item in selected):
        raise RuntimeError("批准批次包含非 2026-11-20 完成的工作区")
    if sum(item["bytes"] for item in selected) != batch["bytes"]:
        raise RuntimeError("批准批次字节数不一致")
    for run_id in run_ids:
        path = ROOT / "scratch" / run_id
        if path.is_symlink() or not path.is_dir():
            raise RuntimeError(f"批准工作区不存在或不是普通目录: {run_id}")
    return payload, run_ids, selected


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check-only", action="store_true")
    args = parser.parse_args()
    payload, run_ids, selected = load_approval()
    summary = {
        "manifest_sha256": EXPECTED_SHA256,
        "approved_batch": APPROVED_BATCH,
        "approved_count": len(run_ids),
        "approved_bytes": sum(item["bytes"] for item in selected),
        "check_only": args.check_only,
    }
    print(json.dumps(summary, ensure_ascii=False), flush=True)
    if args.check_only:
        return 0

    started = datetime.now(UTC)
    print("开始生产清理器复核与删除；只处理上述 620 个 run_id", flush=True)
    removed = clean_scratch(run_ids=run_ids, older_days=7, dry_run=False)
    removed_ids = [item["run_id"] for item in removed]
    if removed_ids != run_ids:
        raise RuntimeError("生产清理器返回的删除清单与批准清单不一致")
    selected_missing = [run_id for run_id in run_ids if (ROOT / "scratch" / run_id).exists()]
    if selected_missing:
        raise RuntimeError(f"仍有 {len(selected_missing)} 个批准工作区未被删除")
    unselected = [item["run_id"] for item in payload["candidates"] if item["run_id"] not in set(run_ids)]
    unselected_missing = [run_id for run_id in unselected if not (ROOT / "scratch" / run_id).is_dir()]
    if unselected_missing:
        raise RuntimeError(f"发现 {len(unselected_missing)} 个未批准候选被删除或缺失")
    result = {
        "approved_batch": APPROVED_BATCH,
        "manifest_sha256": EXPECTED_SHA256,
        "approved_count": len(run_ids),
        "approved_bytes": sum(item["bytes"] for item in selected),
        "deleted_count": len(removed_ids),
        "selected_remaining_count": len(selected_missing),
        "unselected_candidate_count": len(unselected),
        "unselected_missing_count": len(unselected_missing),
        "started_at": started.isoformat(),
        "finished_at": datetime.now(UTC).isoformat(),
        "deleted_run_ids": removed_ids,
    }
    RESULT.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
