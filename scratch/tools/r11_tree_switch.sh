#!/usr/bin/env bash
# Phase 1.1 HEAD 基线的树切换：只临时替换本轮改过的 5 个已跟踪文件。
#   revert  -> 用 `git show HEAD:<path>` 的原始内容覆盖工作文件（备份已存在）
#   restore -> 从 scratch/r11-backup/ 原样恢复
# 不用 git stash / git checkout：Windows git.exe 的写操作被沙箱拒绝，而 WSL git
# 因 core.autocrlf 差异会把几百个换行符噪声文件判为已修改，任何整体回退都会
# 连带改写不属于本轮的文件。这里只做逐文件的字节替换。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent
MODE="${1:-}"
FILES=(
  app/api/v3/app.py
  app/persistence/space_store.py
  app/security/authorization.py
  app/security/identity.py
  web/src/components/enterprise/SpaceGovernance.tsx
)

case "$MODE" in
  revert)
    for f in "${FILES[@]}"; do
      before=$(md5sum "$f" | cut -d' ' -f1)
      git show "HEAD:$f" > "scratch/r11-head-tmp" || { echo "!! git show failed for $f"; exit 1; }
      cp -f scratch/r11-head-tmp "$f"
      after=$(md5sum "$f" | cut -d' ' -f1)
      echo "revert $f $before -> $after"
    done
    rm -f scratch/r11-head-tmp
    ;;
  restore)
    for f in "${FILES[@]}"; do
      base="scratch/r11-backup/$f"
      [ -f "$base" ] || { echo "!! missing backup $base"; exit 1; }
      cp -f "$base" "$f"
      echo "restore $f $(md5sum "$f" | cut -d' ' -f1)"
    done
    ;;
  *)
    echo "usage: r11_tree_switch.sh revert|restore"
    exit 2
    ;;
esac
