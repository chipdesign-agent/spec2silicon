#!/usr/bin/env bash
# P6-e：查启动是否打印本地开发令牌、以及服务令牌交换路由的名字。
set -uo pipefail
cd /
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 2
echo "== serve_unified_isolated 是否公告 bootstrap 令牌 =="
grep -n 'announce_local_bootstrap' scratch/tools/serve_unified_isolated.py || echo "  (未调用)"
echo "== 栈日志里的提示 =="
grep -n -A 2 '本地开发令牌' scratch/tools/p6e-stack.log | cut -c1-90 || echo "  (日志里没有)"
echo "== v3 里的 token 相关路由 =="
grep -rn 'app.post(./api/v3/auth' app/api/v3/*.py | cut -c1-150
grep -rn 'service.token' app/api/v3/*.py | grep -i 'post\|def ' | cut -c1-150 | head -12
