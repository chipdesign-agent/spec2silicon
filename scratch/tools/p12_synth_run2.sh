#!/bin/bash
# Phase 12 真实链路 v2：parse_stat 合同修正后重跑综合，再用 --synth-report 串后端。
set -uo pipefail

REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
cd "$REPO"
mkdir -p out

export EDA_ISOLATION=docker
export EDA_DOCKER_IMAGE=cda-eda:phase12-demo
export CDA_RESOURCE_PROFILE=large
export CDA_WORK_DIR=/home/aw/cda-orfs-work
export PDK_ROOT="$REPO/scratch/pdk/ihp-sg13g2"
mkdir -p "$CDA_WORK_DIR"

PY=~/.venvs/cda/bin/python

echo "=== PDK 输入就位 ==="
ls -la "$PDK_ROOT/lib" "$PDK_ROOT/lef" "$PDK_ROOT/gds" "$PDK_ROOT"/*.map 2>&1 | head -20

echo "=== 1) 真实综合（YosysRunner + synth.ys） ==="
"$PY" scratch/tools/eda.py synth --top fifo \
  --rtl examples/fifo/rtl/fifo.sv \
  --liberty "$PDK_ROOT/lib/sg13g2_stdcell_typ_1p20V_25C.lib" \
  > out/p12_synth.json 2> out/p12_synth.err
echo "synth_exit=$?"
"$PY" - <<'PY'
import json
d = json.load(open("out/p12_synth.json"))
for k in ("status","reason","run_id","tool","isolation","cells","area","area_unit"):
    print(k, "=", d.get(k))
print("cell_types =", len(d.get("cell_types") or {}))
ev = d.get("evidence") or {}
print("evidence n =", len(ev), "| cells line:", (ev.get("cells") or {}).get("line"),
      "| area line:", (ev.get("area") or {}).get("line"))
PY
