#!/usr/bin/env bash
# 记录本轮 5 个改动文件的校验和，并核对备份是否一致（基线切换前后各跑一次）。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent
FILES=(
  app/api/v3/app.py
  app/persistence/space_store.py
  app/security/authorization.py
  app/security/identity.py
  web/src/components/enterprise/SpaceGovernance.tsx
)
for f in "${FILES[@]}"; do
  w=$(md5sum "$f" | cut -c1-32)
  b=$(md5sum "scratch/r11-backup/$f" 2>/dev/null | cut -c1-32)
  printf 'work=%s backup=%s match=%s %s\n' "$w" "$b" "$([ "$w" = "$b" ] && echo yes || echo NO)" "$f"
done
echo "--- git(Windows) view:"
