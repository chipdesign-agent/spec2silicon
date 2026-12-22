#!/usr/bin/env bash
# 便宜的编译前检：先看 flaky 样本能否通过 verilator lint（含 $system/$readmemh 用法）。
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
cd "$REPO" || exit 1
sed -i 's/\r$//' examples/async_fifo/bugs/flaky_jitter.sv
sha256sum examples/async_fifo/bugs/flaky_jitter.sv
timeout 300 docker run --rm -v "$REPO:/repo" -w /repo/examples/async_fifo/bugs cda-eda:6.9 \
    verilator --lint-only -Wall --timing flaky_jitter.sv 2>&1 | head -40
echo "lint_rc=${PIPESTATUS[0]}"
timeout 300 docker run --rm -v "$REPO:/repo" -w /repo/examples/async_fifo/rtl cda-eda:6.9 \
    verilator --lint-only -Wall --timing async_fifo.sv 2>&1 | head -40
echo "golden_lint_rc=${PIPESTATUS[0]}"
