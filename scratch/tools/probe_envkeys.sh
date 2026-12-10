#!/usr/bin/env bash
# 只输出键名与值长度，不回显任何凭据值。
set -u
for f in /mnt/c/Users/aw/IdeaProjects/chipdesign-agent/.env \
         /mnt/c/Users/aw/IdeaProjects/chipdesign-agent/docker/.env.storage; do
  echo "===== $f ====="
  [ -f "$f" ] || { echo "MISSING"; continue; }
  awk -F= '
    /^[A-Za-z_][A-Za-z0-9_]*=/ {
      key = $1
      val = substr($0, index($0, "=") + 1)
      gsub(/^[ \t"'"'"']+|[ \t"'"'"']+$/, "", val)
      printf("%-36s len=%d\n", key, length(val))
    }
  ' "$f"
done
