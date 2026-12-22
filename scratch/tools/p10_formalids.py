"""Phase 10 记账取证：列出各形式任务报告的 run_id / 断言数 / 归档体积。"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for path in sorted(ROOT.glob("out/p10_formal_*.json")):
    raw = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(raw, dict):
        raw = [raw]
    for r in raw:
        blob = json.dumps(r)
        run = re.search(r"run-\d{8}T\d{6}Z-[0-9a-f]{32}", blob)
        print(
            f"{path.name:<34} task={','.join(r.get('tasks') or []):<16} "
            f"mode={r.get('mode')} depth={r.get('depth')} status={r.get('status')} "
            f"assert={r.get('assertion_count')} cover={r.get('cover_count')} "
            f"files={r.get('archive_files')} bytes={r.get('archive_bytes')} "
            f"run={run.group(0) if run else '?'}"
        )
