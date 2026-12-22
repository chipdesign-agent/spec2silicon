#!/usr/bin/env bash
# 在我的 flaky 样本上做最小化二分，定位 Verilator 语法错误的确切来源行。
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
TMP=/home/aw/p11-flaky-probe
mkdir -p "$TMP"
SRC="$REPO/examples/async_fifo/bugs/flaky_jitter.sv"
cp "$SRC" "$TMP/base.sv"

lint() {
    local name=$1
    timeout 300 docker run --rm -v "$TMP:/work" -w /work cda-eda:6.9 \
        verilator --lint-only -Wno-DECLFILENAME -Wno-UNUSEDSIGNAL --timing "$name.sv" 2>&1 \
        | grep -E '^%Error|syntax' | head -4
    echo "  -> ${name}_rc=${PIPESTATUS[0]}"
}

# base：原样
lint base

# noinit：删掉 initial 熵源块（32-38 行）与声明（30-31 行），把 jitter_bit 写成常量
sed -e '30,38d' -e 's/full <= jitter_bit /full <= 1'\''b0 ? /' "$SRC" > "$TMP/noinit.sv"
grep -n "full <= 1'b0" "$TMP/noinit.sv"
lint noinit

# notern：保留 initial，但 full 用 golden 单一表达式
sed -e 's/full <= jitter_bit ? (wgn == {~rq2\[AW\], rq2\[AW-1:0\]}) : (wgn == {~rq2\[AW:AW-1\], rq2\[AW-2:0\]});/full <= (wgn == {~rq2[AW:AW-1], rq2[AW-2:0]});/' "$SRC" > "$TMP/notern.sv"
grep -n "full <=" "$TMP/notern.sv"
lint notern
