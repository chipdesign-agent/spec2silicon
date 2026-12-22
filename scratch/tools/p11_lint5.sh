#!/usr/bin/env bash
# 验证假设：模块体内的非 ASCII 注释导致 Verilator 5.050 词法错位。
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
TMP=/home/aw/p11-flaky-probe
SRC="$REPO/examples/async_fifo/bugs/flaky_jitter.sv"
lint() {
    timeout 300 docker run --rm -v "$TMP:/work" -w /work cda-eda:6.9 \
        verilator --lint-only -Wno-DECLFILENAME -Wno-UNUSEDSIGNAL --timing "$1.sv" 2>&1 \
        | grep -E '^%Error' | head -3
    echo "  -> $1_rc=${PIPESTATUS[0]}"
}
# ascii：整份文件剔除非 ASCII 字节
tr -cd '\11\12\15\40-\176' < "$SRC" > "$TMP/ascii.sv"
grep -n '非' "$TMP/ascii.sv"; echo "ascii 剩余非 ASCII 行数=$(grep -cP '[^\x00-\x7F]' "$TMP/ascii.sv")"
lint ascii
# pureascii：模块体起，且完全 ASCII
sed -n '/^module async_fifo/,$p' "$SRC" | tr -cd '\11\12\15\40-\176' > "$TMP/pureascii.sv"
lint pureascii
