#!/bin/bash
# Phase 12 真实后端：接在已 OK 的综合报告之后，跑 OpenROAD 全流程 + KLayout streamout。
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

echo "start=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
"$PY" scratch/tools/eda.py backend --top fifo \
  --pdk-config examples/fifo/backend/pdk.ihp-sg13g2.json \
  --synth-report out/p12_synth.json \
  --clock clk --period-ns 10 --utilization 30 --core-space 5 \
  > out/p12_backend.json 2> out/p12_backend.err
echo "backend_exit=$? end=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
tail -c 600 out/p12_backend.err
"$PY" - <<'PY'
import json
d = json.load(open("out/p12_backend.json"))
for k in ("status", "reason", "run_id", "isolation", "pdk", "flow_steps",
          "area_um2", "wns_ns", "drc_violations", "signoff", "simulation_pass"):
    print(k, "=", d.get(k))
ev = d.get("evidence") or {}
print("evidence:", {k: v.get("line") for k, v in sorted(ev.items())})
print("artifacts:", sorted((d.get("artifacts") or {}).keys()))
PY
