#!/usr/bin/env bash
# 重启 v3 容器并等待健康检查通过（供浏览器验收前的环境准备）。
set -uo pipefail
docker restart cda-v3 >/dev/null
for i in $(seq 1 40); do
  sleep 3
  code=$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8001/api/v3/health || echo 000)
  if [ "$code" = "200" ]; then
    echo "v3 healthy after $((i * 3))s"
    break
  fi
done
echo "--- direct 8001 ---"
curl -s http://127.0.0.1:8001/api/v3/health | head -c 700
echo
echo "--- proxied 8080 ---"
curl -s -o /dev/null -w 'health=%{http_code}\n' http://127.0.0.1:8080/api/v3/health
curl -s http://127.0.0.1:8080/api/v3/health | head -c 400
echo
echo "--- spaces ---"
curl -s http://127.0.0.1:8080/api/v3/spaces | head -c 700
echo
