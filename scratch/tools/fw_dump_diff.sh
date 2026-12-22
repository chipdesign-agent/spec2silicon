#!/usr/bin/env bash
# Dump the Stage B working-tree diff into a readable file (avoids PowerShell mangling).
set -u
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
OUT=scratch/tools/fw_stage_b_diff.txt
{
  echo "===== HEADER: HEAD=$(git rev-parse --short HEAD) ====="
  git --no-pager diff HEAD --stat -- app docs
  echo
  echo "===== CYCLE_TRACE (new file) ====="
  cat app/tools/eda/cycle_trace.py | head -0
  echo "(untracked; see the file itself)"
  echo
  echo "===== DIFF: drivers.py ====="
  git --no-pager diff HEAD -- app/verification/packages/drivers.py
  echo
  echo "===== DIFF: simulation.mk ====="
  git --no-pager diff HEAD -- app/tools/eda/simulation.mk
  echo
  echo "===== DIFF: cocotb_runner.py ====="
  git --no-pager diff HEAD -- app/tools/eda/cocotb_runner.py
  echo
  echo "===== DIFF: regression/service.py ====="
  git --no-pager diff HEAD -- app/regression/service.py
  echo
  echo "===== DIFF: v2/schemas.py ====="
  git --no-pager diff HEAD -- app/workflow/v2/schemas.py
  echo
  echo "===== DIFF: v2/simulation.py ====="
  git --no-pager diff HEAD -- app/workflow/v2/simulation.py
  echo
  echo "===== DIFF: v2/nodes.py ====="
  git --no-pager diff HEAD -- app/workflow/v2/nodes.py
  echo
  echo "===== DIFF: v2/export.py ====="
  git --no-pager diff HEAD -- app/workflow/v2/export.py
  echo
  echo "===== DIFF: v2/context.py ====="
  git --no-pager diff HEAD -- app/workflow/v2/context.py
  echo
  echo "===== DIFF: agent/context/debug_context.py ====="
  git --no-pager diff HEAD -- app/agent/context/debug_context.py
} > "$OUT" 2>&1
wc -l "$OUT"
