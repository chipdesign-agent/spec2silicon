#!/usr/bin/env bash
# 看用户刚刚真实点击产生的请求：哪个 design id、哪些端点 404。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 2
LOG=scratch/tools/p15-edge.log

echo "== 最近 40 行非静态请求 =="
grep -aE '"/(api|_scratch)' "$LOG" | tail -40 \
  | sed -E 's/^.*"([A-Z]+ [^"]+)" ([0-9]{3}).*$/\2  \1/' | cut -c1-140

echo
echo "== 各 design id 的请求计数 =="
grep -aoE '(designs|design)/[0-9a-f]{16,}' "$LOG" | sort | uniq -c | sort -rn

echo
echo "== 404 且含 orfs/implementation 的行 =="
grep -a '" 404' "$LOG" | grep -aiE 'orfs|implementation|flow' | tail -8 | cut -c1-170

echo
echo "== 本轮真实 design（库里）=="
~/.venvs/cda/bin/python scratch/tools/p15_probe_runs.py 2>&1 | head -12
