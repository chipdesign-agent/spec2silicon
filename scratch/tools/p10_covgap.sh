#!/usr/bin/env bash
# Phase 10 §10.4-3 定性：把未触达的行/翻转点从工具原生 LCOV 里挑出来（只读）。
RD=$1
echo "== run_dir=$RD"
echo "== export-line.json argv =="
grep -o '"[^"]*"' "$RD/export-line.json" | grep -v '^"[a-z_]*"$' | tr '\n' ' ' | head -c 600
echo
echo "== coverage.info 中 hit=0 的行 =="
grep -E '^DA:[0-9]+,0$' "$RD/coverage.info"
echo "== toggle.info 中 hit=0 的条目 =="
grep -E '^DA:[0-9]+,0$' "$RD/toggle.info" | head -40
echo "== toggle.info 总条数 / hit0 条数 =="
grep -c '^DA:' "$RD/toggle.info"
grep -cE '^DA:[0-9]+,0$' "$RD/toggle.info"
