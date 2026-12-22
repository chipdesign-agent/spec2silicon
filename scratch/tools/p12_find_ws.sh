#!/bin/bash
# 定位 P12 真实运行工作区（synthesis run_id），并检查 stat/netlist 是否还在宿主侧。
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
grep -rn "scratch" app/runtime/workspace.py | head -20
echo "=== 候选工作区 ==="
for d in scratch/runs/run-20261213T1244* /home/aw/cda-runs/run-20261213T1244* out/run-20261213T1244*; do
  [ -e "$d" ] && ls -la "$d"
done
