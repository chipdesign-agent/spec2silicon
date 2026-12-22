"""Phase 9：回显真实 formal 运行的原生结论字段（数据只来自报告 JSON）。"""
from __future__ import annotations

import json
from pathlib import Path

path = Path(__file__).resolve().parents[2] / "out" / "p9_formal_fifo_all.json"
text = path.read_text(encoding="utf-8")
if not text.strip():
    raise SystemExit("formal 输出为空")
for report in json.loads(text):
    print("tasks", report["tasks"], "mode", report["mode"], "depth", report["depth"],
          "tool", report["tool_status"], "status", report["status"])
    print("  assert", report["assertion_count"], "cover", report["cover_count"],
          "cover_hits", list(report["cover_hits"]))
    print("  traces", len(report["trace_artifacts"]), "logs", len(report["engine_log_artifacts"]),
          "archive", report["archive_files"], report["archive_bytes"],
          "complete", report["archive_complete"])
    print("  isolation", report["isolation"], "signoff", report["signoff"],
          "simulation_pass", report["simulation_pass"])
    print("  workspace", report["workspace"])
    print("  reason", report["reason"])
