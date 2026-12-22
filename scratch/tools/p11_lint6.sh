#!/usr/bin/env bash
# 记录根因假设：Verilator 5.050 预处理会在 // 注释里识别反引号（`），
# 手工版样本正是因此报出借位语法错误。这里用最小复现确认。
TMP=/home/aw/p11-flaky-probe
cp "$TMP/flaky_jitter.sv" "$TMP/bt.sv"
sed -i '4i // a comment with a `backtick` pair inside' "$TMP/bt.sv"
sed -n '1,6p' "$TMP/bt.sv"
timeout 300 docker run --rm -v "$TMP:/work" -w /work cda-eda:6.9 \
    verilator --lint-only -Wno-DECLFILENAME -Wall --timing bt.sv 2>&1 | grep -E '^%Error' | head -4
echo "backtick_in_comment_rc=${PIPESTATUS[0]}"
cp "$TMP/flaky_jitter.sv" "$TMP/mb.sv"
sed -i '4i // 注释里带反引号 `x` 和多字节字符' "$TMP/mb.sv"
timeout 300 docker run --rm -v "$TMP:/work" -w /work cda-eda:6.9 \
    verilator --lint-only -Wno-DECLFILENAME -Wall --timing mb.sv 2>&1 | grep -E '^%Error' | head -4
echo "backtick_multibyte_rc=${PIPESTATUS[0]}"
