#!/usr/bin/env bash
# 执行基线提交：先看钩子与环境，再 add/commit，最后打印可回滚点。
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
export LC_ALL=C.UTF-8

echo "===== 0. 前置检查 ====="
echo "-- hooks（非 sample 的才会跑）:"
ls .git/hooks 2>/dev/null | grep -v '\.sample$' | sed 's/^/   /' || echo "   none"
echo "-- git identity: $(git config --get user.name) / $(git config --get user.email)"
PRE=$(git rev-parse HEAD)
echo "-- HEAD before: $PRE"

echo
echo "===== 1. 暂存（.env / runs / artifacts / scratch 产物已被忽略）====="
git add -A 2>&1 | tail -3
echo "-- staged 计数: $(git diff --cached --name-only | wc -l)"
echo "-- 确认 .env 未被暂存: $(git diff --cached --name-only | grep -c '^\.env$') 条"
echo "-- 暂存里是否有 xml/bkp 产物: $(git diff --cached --name-only | grep -cE '\.xml$|p12-bkp') 条"
echo "-- 新增文件数: $(git diff --cached --diff-filter=A --name-only | wc -l)"

echo
echo "===== 2. 提交 ====="
git commit -F scratch/p12-bkp/baseline_msg.txt 2>&1 | tail -8
RC=$?
POST=$(git rev-parse HEAD)
echo "commit rc=$RC"
echo "-- HEAD after : $POST"
[ "$PRE" != "$POST" ] && echo "ROLLBACK POINT: git reset --hard $PRE" || echo "!!! 未产生新提交"

echo
echo "===== 3. 提交后状态 ====="
echo "-- 剩余未跟踪: $(git status --porcelain | grep -c '^??')"
echo "-- 剩余已改: $(git status --porcelain | grep -c '^ M')"
git log --oneline -2
