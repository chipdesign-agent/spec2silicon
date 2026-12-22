#!/usr/bin/env bash
# 聚合边缘日志：401/404 的具体端点，判定是否为前端脏引用还是登录前探测。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 2
LOG=scratch/tools/p15-edge.log

echo "== 401 端点 =="
grep -a '" 401' "$LOG" | grep -oE '"[A-Z]+ [^"]+"' | sort | uniq -c

echo "== 404 端点（去 run/design id 后聚合）=="
grep -a '" 404' "$LOG" | grep -oE '"[A-Z]+ [^"]+"' | sed -E 's#(designs|runs|tasks)/[0-9a-f]+#\1/<id>#g' | sort | uniq -c

echo "== 202 端点 =="
grep -a '" 202' "$LOG" | grep -oE '"[A-Z]+ [^"]+"' | sort | uniq -c

echo "== 全部静态资源是否 200（防缓存假象）=="
grep -ac 'assets/' "$LOG"
grep -a 'assets/' "$LOG" | grep -ac '" 200'

echo "== 本轮已知 design id 与浏览器实际请求过的 design id =="
grep -aoE 'designs/[0-9a-f]{8,}' "$LOG" | sort | uniq -c | sort -rn | head -6
