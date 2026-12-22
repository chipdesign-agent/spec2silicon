#!/usr/bin/env bash
# Phase 10 收尾取证：spi 复跑明细 + 后端门禁（单测 + ruff）。
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
PY=/home/aw/.venvs/cda/bin/python
cd "$REPO" || exit 1
"$PY" "$REPO/scratch/tools/p10_show.py" p10_spi_recheck.json
echo "########## unit ##########"
timeout 1500 "$PY" -m pytest tests/unit -q 2>&1 | tail -6
echo "unit_exit=${PIPESTATUS[0]}"
echo "########## ruff ##########"
UVX_BIN=/home/aw/.local/bin/uvx
timeout 600 "$UVX_BIN" ruff@0.17.6 check app tests 2>&1 | tail -6
echo "ruff_exit=${PIPESTATUS[0]}"
