#!/usr/bin/env bash
# 清理本验收专用的一次性基础设施容器（仅 cda-uni-*，绝不碰实时存储/其它容器）。
names="$(docker ps -aq --filter 'name=cda-uni-' 2>/dev/null)"
if [ -n "$names" ]; then
  echo "removing: $(echo "$names" | tr '\n' ' ')"
  docker rm -f $names 2>&1 || true
else
  echo "no cda-uni-* containers"
fi
docker ps --format '{{.Names}} {{.Status}}' 2>&1 | grep -E 'cda-' || echo "(no cda-* running)"
