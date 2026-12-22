#!/bin/bash
# 提取 Phase 12 探测结果里的工具版本与状态，供 COMPAT 登记使用。
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
.venv/Scripts/python.exe 2>/dev/null --version >/dev/null || true
python3 - <<'PY'
import json
d = json.load(open("out/p12_probe_environment.json"))
print("captured_at", d.get("captured_at"), "| isolation", d.get("isolation"), "| image", d.get("image"))
print("formal_status", d.get("formal_status"), "| backend_status", d.get("backend_status"))
for k, v in sorted(d["items"].items()):
    raw = (v.get("raw_output") or "").strip().replace("\n", " | ")[:110]
    print(f"{k:16s} {v['status']:14s} {raw or (v.get('reason') or '')[:110]}")
PY
