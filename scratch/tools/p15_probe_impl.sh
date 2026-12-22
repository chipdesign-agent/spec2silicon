#!/usr/bin/env bash
# 定界 implementation / ORFS 的 404：是脏 design id，还是当前进程根本没有这条路由。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 2
LOG=scratch/tools/p15-edge.log
REAL=936439c6b5c74224b2aec69be30ae661
STALE=2eefe24deb224b568954a2ee016f6d31
BASE=http://127.0.0.1:8101/api/v3/workspaces/local/default/dev

echo "== 日志里 implementation / orfs 相关行（原样）=="
grep -ainE 'implementation|orfs' "$LOG" | tail -12 | cut -c1-190

echo
echo "== 直接打 API：真实 design 的 implementation 端点是否存在 =="
for p in "designs/$REAL" "designs/$REAL/implementation/flows" "implementation/flows" "implementation/environments"; do
  code=$(curl -s -o /dev/null -w '%{http_code}' "$BASE/$p")
  echo "  $code  /$p"
done

echo
echo "== 同样端点打脏 id =="
for p in "designs/$STALE" "designs/$STALE/implementation/flows"; do
  code=$(curl -s -o /dev/null -w '%{http_code}' "$BASE/$p")
  echo "  $code  /$p"
done

echo
echo "== 脏 id 的 404 响应体（看后端到底怎么说的）=="
curl -s -w '\n' "$BASE/designs/$STALE" | head -c 400
echo
echo "== 真实 id 的 design 响应（确有此设计）=="
curl -s "$BASE/designs/$REAL" | head -c 300
