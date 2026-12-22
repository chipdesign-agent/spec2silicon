#!/usr/bin/env bash
# 汇总 P6-b/c/d 各轮真实门禁输出，供 PROGRESS 记账引用（只读）。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 2
echo "== PROGRESS 里的 P6 小节 =="
grep -n '^## .*(P6\|^## P6\|P6-' PROGRESS.md | tail -20
echo
for f in web_test_p6b web_test_p6c web_test_p6d web_typecheck_p6b web_typecheck_p6c web_typecheck_p6d web_build_p6; do
  echo "----- $f.log -----"
  if [ -f "scratch/tools/$f.log" ]; then
    grep -E 'Test Files|Tests |errors? |error TS|built in|Exit code|✓|failed' "scratch/tools/$f.log" | tail -n 6 | cut -c1-160
  else
    echo "（无此文件）"
  fi
done
echo "===== 后端门禁日志（若有）====="
ls -1 scratch/tools/ | grep -iE 'p6d|backend|pytest|verify' | head -20
