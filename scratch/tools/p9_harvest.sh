#!/usr/bin/env bash
# Phase 9 记账取证：从真实运行 JSON 里抽计数（不手抄）。
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
PY=/home/aw/.venvs/cda/bin/python
cd "$REPO" || exit 1
"$PY" "$REPO/scratch/tools/p9_harvest.py"
