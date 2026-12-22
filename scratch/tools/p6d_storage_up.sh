#!/usr/bin/env bash
# 起本机 MySQL 存储容器并等它就绪（集成测试门禁前置）。
set -uo pipefail
docker start cda-storage-mysql >/dev/null 2>&1 || echo "start failed"
for _ in $(seq 1 40); do
  status=$(docker inspect --format '{{.State.Health.Status}}' cda-storage-mysql 2>/dev/null || echo missing)
  if [ "$status" = healthy ]; then break; fi
  sleep 3
done
echo "storage-mysql: ${status:-unknown}"
docker ps --format '{{.Names}}\t{{.Status}}'
