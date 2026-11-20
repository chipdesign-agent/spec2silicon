#!/usr/bin/env bash
# 列出当前 E501（行宽 > 100）的全部行及其原文，供逐条折行使用。
# 用法：bash scratch/tools/e501_dump.sh [输出文件]
set -euo pipefail
cd "$(dirname "$0")/../.."
out=${1:-out/e501_lines.txt}
mkdir -p "$(dirname "$out")"
uv tool run --offline ruff check --select E501 --output-format=concise app tests 2>/dev/null \
  | grep -E '\.py:[0-9]+:[0-9]+:' | cut -d: -f1 | sort -u > out/e501_files.txt || true
: > "$out"
while read -r f; do
  awk -v F="$f" 'length($0) > 100 {printf "%s:%d:%s\n", F, FNR, $0}' "$f" >> "$out"
done < out/e501_files.txt
wc -l "$out"
