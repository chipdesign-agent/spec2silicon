#!/usr/bin/env bash
# 把 Phase 1.2 记录以 CRLF 追加进 PROGRESS.md，并证明原有内容一个字节都没动。
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
SRC=scratch/p12-bkp/progress_block_lf.md
DST=PROGRESS.md

BEFORE_LINES=$(wc -l < "$DST")
BEFORE_MD5=$(head -n "$BEFORE_LINES" "$DST" | md5sum | cut -d' ' -f1)
echo "before: lines=$BEFORE_LINES head_md5=$BEFORE_MD5"

# 纯 LF 块 -> CRLF，追加
sed 's/\r$//; s/$/\r/' "$SRC" > /tmp/p12_block_crlf.md
cp -f "$DST" /tmp/p12_progress_pre.md
cat /tmp/p12_block_crlf.md >> "$DST"

AFTER_LINES=$(wc -l < "$DST")
AFTER_HEAD_MD5=$(head -n "$BEFORE_LINES" "$DST" | md5sum | cut -d' ' -f1)
echo "after : lines=$AFTER_LINES head_md5=$AFTER_HEAD_MD5"
[ "$BEFORE_MD5" = "$AFTER_HEAD_MD5" ] && echo "OK: 原 $BEFORE_LINES 行逐字节未变" || echo "FATAL: 原有内容被改动"

echo "换行一致性: crlf_lines=$(grep -c $'\r' "$DST") / total=$AFTER_LINES"
cmp <(head -n "$BEFORE_LINES" /tmp/p12_progress_pre.md) <(head -n "$BEFORE_LINES" "$DST") \
  && echo "cmp: IDENTICAL"
echo "新节标题:"
grep -n '^## Workspace 一致性 Phase 1.2' "$DST"
tail -3 "$DST" | tr -d '\r'
