#!/usr/bin/env bash
# 单变量确认：模块体内部的中文注释行是否会让 Verilator 5.050 词法出错。
TMP=/home/aw/p11-flaky-probe
cp "$TMP/flaky_jitter.sv" "$TMP/inmod_cn.sv"
LINE=$(sed -n '23p' /mnt/c/Users/aw/IdeaProjects/chipdesign-agent/examples/async_fifo/bugs/flaky_jitter.sv)
echo "anchor=$LINE"
sed -i '/async_reg="true"/a\    // 外部非确定熵源：每次进程启动时 wall-clock 纳秒的最低位。' "$TMP/inmod_cn.sv"
grep -n 'async_reg' "$TMP/inmod_cn.sv"
timeout 300 docker run --rm -v "$TMP:/work" -w /work cda-eda:6.9 \
    verilator --lint-only -Wno-DECLFILENAME -Wall --timing inmod_cn.sv 2>&1 | grep -E '^%Error' | head -4
echo "in_module_chinese_comment_rc=${PIPESTATUS[0]}"
