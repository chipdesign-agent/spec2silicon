#!/bin/bash
# Phase 12 环境探测：只读，不构建、不删除任何东西。
set -u
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent

echo "=== 本机镜像 ==="
docker images --format '{{.Repository}}:{{.Tag}}\t{{.ID}}\t{{.Size}}' | sort

echo
echo "=== openroad/orfs:latest digest + Config ==="
docker image inspect openroad/orfs:latest \
  --format 'Id={{.Id}}' 2>&1
docker inspect --type=image openroad/orfs:latest \
  --format '{{json .RepoDigests}}' 2>&1

echo
echo "=== orfs 镜像内 PATH / which ==="
docker run --rm --network=none --entrypoint sh openroad/orfs:latest -c '
echo "PATH=$PATH";
for t in yosys openroad klayout magic netgen; do
  printf "%-8s %s\n" "$t" "$(command -v "$t" 2>/dev/null || echo NOT_IN_PATH)";
done' 2>&1
