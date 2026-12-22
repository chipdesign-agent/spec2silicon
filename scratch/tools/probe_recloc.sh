#!/usr/bin/env bash
set -u
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1

echo '=== R1. 磁盘上的录制目录 ==='
find . -path ./node_modules -prune -o -name '*.json' -newermt '2026-01-01' -print 2>/dev/null \
  | grep -E '/[0-9a-f]{32}\.json$' | head -5
echo '命中文件数：'
find . -name '*.json' 2>/dev/null | grep -cE '/[0-9a-f]{32}\.json$'

echo
echo '=== R2. LLM_RECORD_DIR 默认值与 provenance ==='
grep -rn 'LLM_RECORD_DIR' app scripts docs *.md .env.example 2>/dev/null | head
