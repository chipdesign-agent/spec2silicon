#!/usr/bin/env bash
# Phase 9 第 22 段：把镜像内 sby v0.70 的源码取到仓库 scratch 以便逐行核对 status 写法。
LOG=/home/aw/cda-p9-sbysrc.log
OUT=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scratch/p9_sby_src
: > "$LOG"
rm -rf "$OUT"; mkdir -p "$OUT"
docker run --rm --entrypoint bash -v "$OUT:/out" cda-eda:formal -c '
  cp /opt/sby/sbysrc/*.py /out/ ;
  cp /opt/sby/PINNED_COMMIT /out/PINNED_COMMIT ;
  git -C /opt/sby describe --tags > /out/GIT_DESCRIBE ;
  ls -l /out | head -20
' >> "$LOG" 2>&1
echo "exit=$?" >> "$LOG"
sha256sum "$OUT"/sby_core.py >> "$LOG" 2>&1
cat "$LOG"
