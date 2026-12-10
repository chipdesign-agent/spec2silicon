#!/usr/bin/env bash
# Phase 1.2 报告用：用 mtime 判定"本轮真的碰过哪些文件"，并复核 CRLF 结论。
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1

echo "=== git 换行配置 ==="
git config --get core.autocrlf || echo "core.autocrlf=<unset>"
git config --get i.multiprocessor 2>/dev/null || true
ls .gitattributes 2>/dev/null || echo ".gitattributes=<absent>"

echo
echo "=== 那 3 个 tsc 报错文件：逐文件三重校验 ==="
for f in web/src/pages/ProjectDetailPage.test.tsx \
         web/src/components/design/DesignWorkspace.test.tsx \
         web/src/pages/WaveformPage.test.tsx; do
  echo "--- $f"
  echo -n "  status          : "; git status --porcelain -- "$f" | head -1
  echo -n "  diff HEAD       : "; git diff --ignore-cr-at-eol --numstat HEAD -- "$f" | head -1
  echo -n "  raw diff HEAD   : "; git diff --numstat HEAD -- "$f" | head -1
  echo -n "  bytes(worktree) : $(wc -c < "$f" 2>/dev/null)"
  echo -n "  bytes(HEAD)     : $(git show "HEAD:$f" 2>/dev/null | wc -c)"
  echo -n "  md5 worktree/HEAD : $(md5sum "$f" 2>/dev/null | cut -c1-8)/$(git show "HEAD:$f" 2>/dev/null | md5sum | cut -c1-8)"
  echo
done

echo "=== 本轮会话时间窗（以 Stage D 组件为锚）==="
REF=web/src/components/CapabilityNotice.tsx
REFMT=$(stat -c %Y "$REF")
echo "  anchor $REF mtime=$(date -d @"$REFMT" -Iseconds)"
echo
echo "=== worktree 中 mtime >= anchor-12h 的跟踪文件（即本轮可能碰过）==="
git diff --ignore-cr-at-eol --name-only HEAD | while read -r f; do
  [ -f "$f" ] || continue
  m=$(stat -c %Y "$f")
  if [ "$m" -ge $((REFMT - 43200)) ]; then
    printf '  %s  %s\n' "$(date -d @"$m" '+%m-%d %H:%M')" "$f"
  fi
done

echo
echo "=== 未跟踪新文件里 mtime >= anchor-12h 的（本轮新建）==="
git status --porcelain | grep '^??' | sed 's/^?? //' | while read -r f; do
  target="${f%/}"
  if [ -f "$target" ]; then
    m=$(stat -c %Y "$target")
    if [ "$m" -ge $((REFMT - 43200)) ]; then
      printf '  %s  %s\n' "$(date -d @"$m" '+%m-%d %H:%M')" "$target"
    fi
  fi
done

echo
echo "=== 校验 junit 落盘 ==="
ls -la scratch/p12-infra-recheck.xml 2>/dev/null || echo "  <missing>"
