#!/usr/bin/env bash
# Phase 9：宿主流水线可得性（conda/micromamba）+ ORFS 自带 yosys 的真实版本。
LOG=/home/aw/cda-formal-alts.log
: > "$LOG"

echo "== host package managers ==" >> "$LOG"
for t in conda mamba micromamba spack pipx apt-get; do
  printf '%-12s %s\n' "$t" "$(command -v "$t" 2>/dev/null || echo MISSING)" >> "$LOG"
done
ls -d /home/aw/.conda /home/aw/miniconda3 /home/aw/anaconda3 /home/aw/mambaforge 2>&1 >> "$LOG"
ls /home/aw/.local/bin >> "$LOG" 2>&1

echo "== ORFS image: yosys under /OpenROAD-flow-scripts ==" >> "$LOG"
docker run --rm --entrypoint sh openroad/orfs:latest -c '
  Y=/OpenROAD-flow-scripts/tools/install/yosys/bin/yosys
  ls -l $Y 2>&1
  $Y -V 2>&1; echo "vexit=$?"
  echo "-- builtin slang --"; $Y -Q -T -p "help read_slang" 2>&1 | tail -3; echo "exit=$?"
  echo "-- plugin dir --"; ls /OpenROAD-flow-scripts/tools/install/yosys/lib/yosys/plugins-* 2>&1 | head
  echo "-- formal read --"; $Y -Q -T -p "help read_verilog" 2>&1 | grep -c formal
  echo "-- sby? --"; ls /OpenROAD-flow-scripts/tools/install/*/bin 2>/dev/null | grep -i "sby\|smtbmc" | head
' >> "$LOG" 2>&1

echo "== pip: yosys-slang on PyPI? ==" >> "$LOG"
/home/aw/.local/bin/uv pip install --python /home/aw/cda-formal-venv/bin/python \
  --dry-run yosys-slang >> "$LOG" 2>&1
echo "pipslang_exit=$?" >> "$LOG"
echo "ALTS_DONE"
