#!/usr/bin/env bash
# Phase 11 §11.2-1 / §11.3-6：真实采集 FST 波形，并用 WaveformRef 登记。
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
PY=/home/aw/.venvs/cda/bin/python
LOG=/home/aw/cda-p11-trace.log
: > "$LOG"
cd "$REPO" || exit 1

echo "=== 1) Makefile 解析检查（make -n trace）===" >> "$LOG"
timeout 300 docker run --rm -v "$REPO:/repo" -w /repo cda-eda:6.9 \
    make -n -C examples/fifo trace >> "$LOG" 2>&1
echo "dryrun_rc=$?" >> "$LOG"

echo "=== 2) 真实采集：缺陷样本 + trace 目标 ===" >> "$LOG"
timeout 1500 docker run --rm -v "$REPO:/repo" -w /repo cda-eda:6.9 \
    make -C examples/fifo trace RTL=bugs/bug_full_off_by_one.sv \
    > /home/aw/p11-trace-make.log 2>&1
echo "make_rc=$?" >> "$LOG"
tail -25 /home/aw/p11-trace-make.log >> "$LOG"

echo "=== 3) 产物核对 ===" >> "$LOG"
ls -l examples/fifo/out/trace/ >> "$LOG" 2>&1
find examples/fifo/out/trace -maxdepth 2 -type f -printf '%s\t%p\n' >> "$LOG" 2>&1
FST=$(find examples/fifo/out/trace -name dump.fst | head -1)
echo "fst_path=${FST:-NONE}" >> "$LOG"
if [ -n "${FST:-}" ]; then
    head -c 4 "$FST" | od -c | head -2 >> "$LOG"
    sha256sum "$FST" >> "$LOG"
fi
echo "=== 4) results.xml 真实计数 ===" >> "$LOG"
XML=$(find examples/fifo/out/trace -name results.xml | head -1)
if [ -n "${XML:-}" ]; then
    "$PY" "$REPO/scripts/check_results.py" --results "$XML" --expected-tests 7 >> "$LOG" 2>&1
    echo "check_results_rc=$?" >> "$LOG"
    grep -o 'name="[^"]*"' "$XML" | head -12 >> "$LOG"
fi
echo "=== 5) WaveformRef 登记（只读模型构造）===" >> "$LOG"
"$PY" "$REPO/scratch/tools/p11_waveform_ref.py" "${FST:-}" >> "$LOG" 2>&1
tail -70 "$LOG"
