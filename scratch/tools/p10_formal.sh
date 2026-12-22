#!/usr/bin/env bash
# Phase 10 §10.4-4：L1-L4 各设计的形式 bmc 真实跑（复用 Phase 9 已锁定的探测环境）。
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
LOG=/home/aw/cda-p10-formal.log
: > "$LOG"
cd "$REPO" || exit 1
PY=/home/aw/.venvs/cda/bin/python
export EDA_ISOLATION=docker
export EDA_DOCKER_IMAGE=cda-eda:formal
ENV=$REPO/out/p9_probe_environment.json
for task in async_fifo_bmc apb_bmc uart_bmc spi_bmc axi_lite_bmc; do
  echo "===== $task =====" >> "$LOG"
  timeout 1500 "$PY" "$REPO/scratch/tools/eda.py" formal "$task" --environment "$ENV" \
    > "$REPO/out/p10_formal_$task.json" 2>> "$LOG"
  echo "${task}_exit=$?" >> "$LOG"
  "$PY" "$REPO/scratch/tools/p10_show_formal.py" "p10_formal_$task.json" >> "$LOG" 2>&1
done
tail -60 "$LOG"
