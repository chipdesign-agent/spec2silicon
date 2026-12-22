#!/bin/bash
# 按仓库官方口径（Makefile: LINT_PATHS ?= app tests）重跑 ruff。
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
/home/aw/.local/bin/uv tool run --offline ruff check app tests > scratch/tools/p13d/ruff_official.log 2>&1
echo "ruff_official_exit=$? tail=$(tail -n 1 scratch/tools/p13d/ruff_official.log)"
