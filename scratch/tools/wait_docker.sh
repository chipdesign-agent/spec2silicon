#!/usr/bin/env bash
# 轮询 Docker 引擎就绪，最多等 ~180 秒；就绪后打印 ServerVersion。
export HOME=/home/aw
for i in $(seq 1 36); do
  ver=$(docker info --format '{{.ServerVersion}}' 2>/dev/null)
  if [ -n "$ver" ]; then
    echo "DOCKER_UP after ~$((i * 5))s server=$ver"
    exit 0
  fi
  sleep 5
done
echo "STILL_DOWN"
exit 1
