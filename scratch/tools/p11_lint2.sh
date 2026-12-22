#!/usr/bin/env bash
# 判断 flaky 样本的语法错误来自注释（UTF-8）还是代码本身。
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
cd "$REPO" || exit 1
TMP=/home/aw/p11-flaky-probe
rm -rf "$TMP"; mkdir -p "$TMP"
sed -i 's/\r$//' examples/async_fifo/bugs/flaky_jitter.sv
sed -n '/^module async_fifo/,$p' examples/async_fifo/bugs/flaky_jitter.sv > "$TMP/no_comment.sv"
sed -n '58p' examples/async_fifo/bugs/flaky_jitter.sv | cat -A
wc -l "$TMP/no_comment.sv"
timeout 300 docker run --rm -v "$TMP:/work" -w /work cda-eda:6.9 \
    verilator --lint-only -Wall --timing no_comment.sv 2>&1 | head -20
echo "no_comment_rc=${PIPESTATUS[0]}"
