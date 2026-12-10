#!/usr/bin/env bash
# 等待 Docker 引擎就绪并列出存储容器状态（一次性探测脚本，不进证据目录）。
for _ in $(seq 1 24); do
  if docker info >/dev/null 2>&1; then
    echo "ENGINE_UP"
    docker ps -a --format '{{.Names}} | {{.Status}} | {{.Ports}}'
    exit 0
  fi
  sleep 5
done
echo "ENGINE_TIMEOUT"
exit 1
