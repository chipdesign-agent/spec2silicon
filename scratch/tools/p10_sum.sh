#!/usr/bin/env bash
# Phase 10 §10.4-2 保护性取证：测试文件与 golden RTL 的 checksum 快照（只读）。
# $1 = 输出文件名后缀（before / after）
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
TAG=${1:?before|after}
OUT=/home/aw/cda-p10-tests-${TAG}.sha256
cd "$REPO" || exit 1
{
  for d in async_fifo apb uart spi axi_lite; do
    find examples/$d/verification examples/$d/verification_hidden examples/$d/rtl \
      -type f -name '*.py' -o -type f -name '*.sv' 2>/dev/null
  done | sort | xargs sha256sum
} > "$OUT"
echo "wrote $OUT ($(wc -l < "$OUT") entries)"
