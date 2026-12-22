#!/usr/bin/env bash
# 收口隔离栈：停掉 8101/8100 两个进程，再逐个点名停删两个 infra 容器（不用全局 prune）。
set -uo pipefail

echo "== 停机前 =="
ss -ltn --numeric 2>/dev/null | grep -E ':(8100|8101)' || echo "  8100/8101 已无监听"

for pid in 17493 16552; do
  if [ -d "/proc/$pid" ]; then
    cmd=$(tr '\0' ' ' < "/proc/$pid/cmdline" | cut -c1-90)
    echo "  终止 pid=$pid：$cmd"
    kill "$pid" 2>/dev/null
  else
    echo "  pid=$pid 已不存在"
  fi
done
sleep 4
for pid in 17493 16552; do
  [ -d "/proc/$pid" ] && { echo "  pid=$pid 未响应 SIGTERM，补 SIGKILL"; kill -9 "$pid" 2>/dev/null; }
done

echo
echo "== 逐个点名停删基础设施容器 =="
for c in cda-uni-mysql-772f73a2605c cda-uni-minio-772f73a2605c; do
  if docker ps -a --format '{{.Names}}' | grep -qx "$c"; then
    docker stop "$c" >/dev/null 2>&1
    docker rm -f -v "$c" >/dev/null && echo "  已删除 $c"
  else
    echo "  $c 不存在（跳过）"
  fi
done

echo
echo "== 停机后 =="
ss -ltn --numeric 2>/dev/null | grep -E ':(8100|8101)' || echo "  8100/8101 端口已释放"
docker ps -a --format '{{.Names}}\t{{.Status}}'
