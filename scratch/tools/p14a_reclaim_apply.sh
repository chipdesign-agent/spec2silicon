#!/usr/bin/env bash
# 按工具自身的归属规则回收已退出的一次性隔离容器（候选已在 DRY-RUN 里列明）。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
~/.venvs/cda/bin/python scripts/reclaim_containers.py --apply 2>&1 | tail -20
echo "=== after ==="
docker ps -a --format '{{.Names}} {{.Status}}' | head -10
docker system df --format '{{.Type}} {{.Total}} {{.Active}} {{.Size}}' | head -6
