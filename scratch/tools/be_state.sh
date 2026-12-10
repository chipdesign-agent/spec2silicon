#!/usr/bin/env bash
# 只读探测：本地开发者凭据文件、隔离容器、监听端口、镜像是否存在。
set -uo pipefail

echo "=== local-dev-login.env ==="
ls -la /home/aw/.config/chipdesign-agent/local-dev-login.env 2>&1 || true

echo "=== cda containers ==="
docker ps -a --format '{{.Names}}\t{{.Status}}' 2>&1 | grep -E 'cda-uni|cda-eda' || echo "(none)"

echo "=== listening ports 8080/8100/8101 ==="
ss -ltn 2>/dev/null | grep -E ':(8080|8100|8101)\b' || echo "(none)"

echo "=== eda images ==="
docker images --format '{{.Repository}}:{{.Tag}}' 2>&1 | grep -E 'cda-eda' || echo "(none)"

echo "=== scratch state files ==="
ls -1 /mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scratch/unified-live-*/instance.json 2>/dev/null || echo "(no instance.json)"

echo "=== python venv ==="
ls -la /home/aw/.venvs/cda/bin/python 2>&1 || echo "(no venv)"
echo "DONE"
