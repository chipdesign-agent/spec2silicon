#!/usr/bin/env bash
# Phase 1.2 报告用：钉死"本轮内容级改动"归属，解释 status/diff 计数打架。
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1

git status --porcelain --untracked-files=no | sed 's/^...//' | sort > /tmp/st.txt
git diff --ignore-cr-at-eol --name-only HEAD | sort > /tmp/df.txt
git diff --name-only HEAD | sort > /tmp/df_raw.txt

echo "status(wt!=idx)      = $(wc -l < /tmp/st.txt)"
echo "diff 忽略CR          = $(wc -l < /tmp/df.txt)"
echo "diff 不忽略CR        = $(wc -l < /tmp/df_raw.txt)"
echo
echo "=== status 有但 忽略CR-diff 无（= 纯换行抖动）==="
comm -23 /tmp/st.txt /tmp/df.txt | tee /tmp/crlf_only.txt | wc -l
comm -23 /tmp/st.txt /tmp/df.txt | head -10
echo
echo "=== 忽略CR-diff 有但 status 无（= 只在 index 里）==="
comm -13 /tmp/st.txt /tmp/df.txt | head -10
echo
echo "=== ProjectDetailPage.test.tsx 是否出现在忽略CR的清单里 ==="
grep -x "web/src/pages/ProjectDetailPage.test.tsx" /tmp/df.txt && echo "  -> 内容级有差异" || echo "  -> 不在清单：纯换行抖动"
echo
echo "=== 那 3 个 tsc 文件的字节差 / 行数（若相等则是每行多 1 个 \\r）==="
for f in web/src/pages/ProjectDetailPage.test.tsx \
         web/src/components/design/DesignWorkspace.test.tsx \
         web/src/pages/WaveformPage.test.tsx; do
  wt=$(wc -c < "$f"); hd=$(git show "HEAD:$f" | wc -c)
  ln=$(wc -l < "$f")
  printf '  %-52s bytes_diff=%s lines=%s\n' "$(basename "$f")" "$((wt - hd))" "$ln"
done
echo
echo "=== SpaceGovernance.tsx 内容级改动是否与本任务相关 ==="
echo "-- numstat:"
git diff --ignore-cr-at-eol --numstat HEAD -- web/src/components/enterprise/SpaceGovernance.tsx
echo "-- diff 摘要（仅 +/- 行，前 40 行）:"
git diff --ignore-cr-at-eol HEAD -- web/src/components/enterprise/SpaceGovernance.tsx | grep -E '^[+-][^+-]' | head -40
echo
echo "=== app/security/authorization.py, identity.py 改动量（本轮未触碰，仅记录）==="
for f in app/security/authorization.py app/security/identity.py; do
  printf '  %-40s %s\n' "$(basename "$f")" "$(git diff --ignore-cr-at-eol --numstat HEAD -- "$f")"
done
