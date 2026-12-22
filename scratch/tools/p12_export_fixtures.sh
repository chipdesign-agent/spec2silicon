#!/bin/bash
# 取证：one_ 常量网是否来自 netlist.v；并把本次真实报告导出为单测 fixture。
set -uo pipefail
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
cd "$REPO" || exit 1
RUN=${1:-run-20261213T130404Z-b96a1d1e09ef42b298809a4f010407a8}
A="$REPO/artifacts/$RUN"
SYNTH=$(~/.venvs/cda/bin/python -c \
  "import json;print(json.load(open('out/p12_synth.json'))['run_id'])" 2>/dev/null)
echo "synth run = $SYNTH"

echo "=== netlist.v 是否出现 one_ / 1'b / 悬空 () ==="
NET=$(ls "$A/netlist_v/v0001/netlist.v" "$REPO/artifacts/$SYNTH/netlist_v/v0001/netlist.v" \
  2>/dev/null | head -1)
echo "netlist: $NET"
echo "one_ 出现次数: $(grep -c 'one_' "$NET" || true)"
echo "1'b 出现次数: $(grep -c "1'b" "$NET" || true)"
echo "悬空 () 出现次数: $(grep -c '(\s*)' "$NET" || true)"
echo "--- 顶层模块头 30 行中的端口声明 ---"
grep -n "^\s*\.\|input\|output" "$NET" | head -6

echo "=== 导出真实报告为 fixture ==="
DEST="$REPO/tests/fixtures/backend/openroad-26Q4"
mkdir -p "$DEST"
for name in report_area_rpt report_wns_rpt report_flow_rpt report_gds_rpt report_router_rpt \
            report_checks_rpt; do
  f=$(ls "$A/$name"/v0001/*.rpt 2>/dev/null | head -1)
  if [ -n "$f" ]; then
    cp "$f" "$DEST/$(basename "$f")"
    printf 'copied %-22s %8s bytes\n' "$(basename "$f")" "$(wc -c < "$DEST/$(basename "$f")")"
  else
    echo "缺失：$name"
  fi
done
echo "=== artifact 目录条目 ==="
ls "$A"
echo "=== report_router.rpt 内含 violations 的行 ==="
grep -n -i "number of violations" "$DEST/report_router.rpt" || echo "（无匹配行）"
echo "=== fixture 的 sha256 ==="
sha256sum "$DEST"/*
