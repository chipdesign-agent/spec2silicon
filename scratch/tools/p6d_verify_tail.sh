#!/usr/bin/env bash
# P6-d：verify.py 剩余两阶段（FIFO 真实仿真 + Phase 5.5 门禁）。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 2
export EDA_DOCKER_IMAGE=cda-eda:6.9
PY=/home/aw/.venvs/cda/bin/python
echo "### 工具探测 ###"
for t in verilator yosys cocotb-config; do
  printf '%s -> %s\n' "$t" "$(command -v "$t" || echo MISSING)"
done
echo "### fifo-verify + p55-gate ###"
"$PY" scripts/verify.py --only fifo-verify --only p55-gate 2>&1 | tail -n 60
echo "verify_exit=${PIPESTATUS[0]}"
