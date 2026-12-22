#!/usr/bin/env bash
# Phase 9：把镜像内真实安装的 yosys-smtbmc 拷到 scratch，用本地工具逐行核对措辞（四层引号下 grep 不可靠）。
LOG=/home/aw/cda-p9-smtbmc-copy.log
OUT=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scratch/p9_smtbmc
: > "$LOG"
rm -rf "$OUT"; mkdir -p "$OUT"
docker run --rm --network=none --entrypoint bash -v "$OUT:/out" cda-eda:formal -c '
  cp /usr/local/bin/yosys-smtbmc /out/yosys-smtbmc
  cp /usr/local/bin/sby /out/sby 2>/dev/null
  ls -l /out
' >> "$LOG" 2>&1
echo "exit=$?" >> "$LOG"
sha256sum "$OUT"/yosys-smtbmc >> "$LOG" 2>&1
cat "$LOG"
