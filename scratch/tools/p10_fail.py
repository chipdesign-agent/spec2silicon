"""Phase 10 诊断：从新一次形式任务的归档里读出 sby 原生失败证据（哪些断言/覆盖失败）。

只读 zip，不重跑工具、不改文件。run_id 从 out/p10_formal_<task>.json 里取。
"""
from __future__ import annotations

import json
import re
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TASKS = ["apb_bmc", "axi_lite_bmc", "async_fifo_bmc"]

for task in TASKS:
    report = json.loads((ROOT / "out" / f"p10_formal_{task}.json").read_text(encoding="utf-8"))
    if isinstance(report, list):
        report = report[0]
    blob = json.dumps(report)
    m = re.search(r"run-[0-9A-Za-zT-Z\-]+", blob)
    run = m.group(0) if m else None
    zip_path = ROOT / "artifacts" / (run or "") / "history" / "v0001" / "formal-history.zip"
    print(f"===== {task} run={run}")
    if not zip_path.exists():
        print("  ARCHIVE MISSING")
        continue
    with zipfile.ZipFile(zip_path) as archive:
        names = sorted(archive.namelist())
        print(f"  entries={len(names)}")
        for name in names:
            print(f"    {name}  {archive.getinfo(name).file_size}")
        for name in names:
            if not (name.endswith("logfile.txt") or name.endswith("status")):
                continue
            text = archive.read(name).decode("utf-8", "replace")
            lines = text.splitlines()
            keep = [
                ln
                for ln in lines
                if re.search(r"FAILED|Violated|Status|ERROR|Warning|assert|cover|Trace|reached", ln, re.I)
            ]
            print(f"  --- [{name}] ({len(lines)} lines) ---")
            print("\n".join(keep[-30:]))
    print()
