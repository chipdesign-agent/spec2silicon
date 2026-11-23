#!/usr/bin/env bash
# 等待 Docker Desktop Linux 引擎就绪（只读轮询，不做任何清理）
for i in $(seq 1 30); do
  out="$(docker info 2>&1 || true)"
  if printf '%s' "$out" | grep -q 'Server Version'; then
    echo "ENGINE_UP at attempt $i"
    printf '%s\n' "$out" | grep 'Server Version'
    exit 0
  fi
  sleep 10
done
echo "ENGINE_DOWN after 300s"
printf '%s\n' "$out" | head -3
exit 1
