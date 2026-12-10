#!/usr/bin/env bash
# Phase 1.2 报告用：区分"内容层面真的改了"与"只是 CRLF 抖动"。
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1

echo "=== 内容层面与 HEAD 不同的跟踪文件（忽略 CRLF）==="
git diff --ignore-cr-at-eol --name-only HEAD > /tmp/p12_real_diff.txt
echo "count=$(wc -l < /tmp/p12_real_diff.txt)"
cat /tmp/p12_real_diff.txt

echo
echo "=== 仅 CRLF 抖动（status 显示 M 但内容等于 HEAD）计数 ==="
git status --porcelain --untracked-files=no | sed 's/^ M //' > /tmp/p12_dirty.txt
total=$(wc -l < /tmp/p12_dirty.txt)
real=$(wc -l < /tmp/p12_real_diff.txt)
echo "status-M total=$total / content-real=$real / crlf-only=$((total - real))"

echo
echo "=== 本轮 Phase 1.2 四个产品/前端文件是否在内容级差异清单里 ==="
for f in app/persistence/space_store.py \
         app/api/v3/app.py \
         web/src/components/CapabilityNotice.tsx \
         web/src/components/enterprise/SpaceGovernance.tsx; do
  if grep -q -x "$f" /tmp/p12_real_diff.txt; then
    echo "  [content-changed] $f"
  else
    echo "  [crlf-only    ] $f"
  fi
done

echo
echo "=== 内容级 diff 行数统计（本轮四个文件）==="
for f in app/persistence/space_store.py app/api/v3/app.py \
         web/src/components/CapabilityNotice.tsx; do
  n=$(git diff --ignore-cr-at-eol --numstat HEAD -- "$f" | awk '{print $1"+" $2"-"}')
  printf '  %-46s %s\n' "$f" "${n:-no-diff}"
done
