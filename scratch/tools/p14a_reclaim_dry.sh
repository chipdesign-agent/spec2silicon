#!/usr/bin/env bash
# 容器回收：先 dry-run 看清候选，再按脚本自身的 --apply 走（不手写 docker rm）。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
~/.venvs/cda/bin/python scripts/reclaim_containers.py 2>&1 | tail -30
