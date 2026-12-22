#!/bin/bash
# 读取 Phase 12 真实执行结果：探测状态、综合与后端报告的 status/reason。
set -u
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent
echo "=== probe.err / compat.err ==="
head -c 600 out/p12_probe.err 2>/dev/null; echo
echo "=== 探测各项 status ==="
python3 - <<'PY'
import json
d = json.load(open("out/p12_probe_environment.json"))
print("captured_at", d["captured_at"], "isolation", d["isolation"], "image", d["image"])
print("formal_status", d["formal_status"], "backend_status", d["backend_status"])
for k, v in d["items"].items():
    raw = (v.get("raw_output") or "").strip().replace("\n", " | ")[:90]
    print(f"{k:14s} {v['status']:13s} {raw or v.get('reason','')[:90]}")
PY
echo
echo "=== synth 报告（status/reason/关键指标） ==="
python3 - <<'PY'
import json
d = json.load(open("out/p12_synth.json"))
for k in ("status","reason","run_id","top","tool","isolation","cells","area","area_unit"):
    print(k, "=", d.get(k))
print("evidence keys:", list(d.get("evidence", {}).keys())[:8])
print("artifacts:", sorted(d.get("artifacts", {}).keys()))
PY
echo
echo "=== backend 报告 ==="
python3 - <<'PY'
import json
d = json.load(open("out/p12_backend.json"))
for k in ("status","reason","run_id","isolation","pdk","flow_steps","area_um2","wns_ns","drc_violations","signoff","simulation_pass"):
    print(k, "=", d.get(k))
print("evidence:", {k: v.get("line") for k, v in d.get("evidence", {}).items()})
print("artifacts:", sorted(d.get("artifacts", {}).keys()))
PY
