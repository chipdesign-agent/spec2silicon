#!/usr/bin/env bash
# 在容器 scratch 挂载目录里找真实 results.xml，重算 sha256 与 manifest 钉住的比对；
# 同时定位父/子 results.xml，核对其计数差异（父失败、子通过）。
set -uo pipefail
ROOT=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
CHILD_PIN=0fa30c6adb0c5e28a03ef12af4315e8c02c44862b566da8ba756f5c329e40608
PARENT_PIN=b8a747b00e3f154d3b77aad4470486c08c769f3427345488390d7ccf275aced1

echo "=== 最近生成的 results.xml（scratch 容器输出） ==="
find "$ROOT/scratch" -name 'results.xml' -newermt '2026-12-08 11:29' -printf '%T@ %s %p\n' 2>/dev/null | sort -n | tail -12

echo
echo "=== 逐个重算 sha256，标记命中父/子钉住值 ==="
while IFS= read -r f; do
  s=$(sha256sum "$f" | cut -d' ' -f1)
  tag=""
  [ "$s" = "$CHILD_PIN" ] && tag=" <== MATCH CHILD(7/0/0)"
  [ "$s" = "$PARENT_PIN" ] && tag=" <== MATCH PARENT(FAILED)"
  printf '%s  %s%s\n' "$s" "$f" "$tag"
done < <(find "$ROOT/scratch" -name 'results.xml' -newermt '2026-12-08 11:29' 2>/dev/null)

echo
echo "=== 子 results.xml 计数（grep testcase/failure） ==="
for f in $(find "$ROOT/scratch" -name 'results.xml' -newermt '2026-12-08 11:35' 2>/dev/null); do
  echo "-- $f"
  grep -oE '<testsuite[^>]*tests="[0-9]+"[^>]*failures="[0-9]+"[^>]*' "$f" | head -1
done
echo "DONE"
