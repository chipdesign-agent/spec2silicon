"""Phase 10 取证：摊平 ``eda.py formal`` 的 FormalReport 输出。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def brief(ref, field: str) -> str:
    return "" if not ref else str(ref.get(field, ""))


for name in sys.argv[1:]:
    path = ROOT / "out" / name
    if not path.exists():
        print(f"{name}: MISSING")
        continue
    try:
        reports = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        print(f"{name}: NOT JSON ({exc.msg})")
        print(path.read_text(encoding="utf-8")[:400])
        continue
    if isinstance(reports, dict):
        reports = [reports]
    for r in reports:
        print(
            f"  {name}: task={r.get('tasks')} mode={r.get('mode')} depth={r.get('depth')} "
            f"engine={r.get('engine')} tool={r.get('tool_status')} status={r.get('status')}"
        )
        print(
            f"      assert={r.get('assertion_count')} cover={r.get('cover_count')} "
            f"hits={list(r.get('cover_hits') or [])} logs={len(r.get('engine_log_artifacts') or [])} "
            f"traces={len(r.get('trace_artifacts') or [])} files={r.get('archive_files')} "
            f"bytes={r.get('archive_bytes')} complete={r.get('archive_complete')} "
            f"rtl={brief(r.get('rtl'), 'checksum')[:20]} reason={str(r.get('reason'))[:70]}"
        )
