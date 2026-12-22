#!/usr/bin/env bash
# 独立复核浏览器验收结论：截图是否存在、提交的 Run 是否真落库、边缘代理的请求状态码分布。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 2

echo "== 截图文件（宿主侧核对大小与时间）=="
ls -l artifacts/accept-2026-12-14-0*.png 2>&1 | awk '{printf "%s %s %s\n", $5, $6" "$7" "$8, $9}'

echo "== 边缘 8100 访问日志的状态码分布 =="
if [ -f scratch/tools/p15-edge.log ]; then
  grep -aoE 'HTTP/1.1" [0-9]{3}' scratch/tools/p15-edge.log | awk '{print $2}' | sort | uniq -c | sort -rn
  echo "非 2xx/3xx 行："
  grep -aE 'HTTP/1.1" (4|5)[0-9]{2}' scratch/tools/p15-edge.log | tail -6 | cut -c1-160
else
  echo "  (无日志)"
fi

echo "== 本轮新起的 EDA 容器（证明提交真的进了受管执行）=="
docker ps -a --format '{{.Names}} {{.Image}} {{.Status}}' | grep -vE 'cda-uni-|cda-storage|cda-v3|cda-web' | head -6

echo "== 隔离库里的 Run 与提交计数 =="
~/.venvs/cda/bin/python scratch/tools/p15_probe_runs.py 2>&1 | head -20
