#!/usr/bin/env bash
# 检查指定文件的行尾风格（仓库现状是 CRLF，新文件需保持一致）
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
for f in "$@"; do
  total=$(wc -l < "$f")
  crlf=$(grep -c $'\r$' "$f" || true)
  printf '%-52s lines=%-5s crlf=%s\n' "$f" "$total" "$crlf"
done
