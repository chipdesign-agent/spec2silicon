#!/usr/bin/env bash
# 从 golden 直接生成 flaky 样本（两处最小改动：插入熵源 initial、full 判定改三态），
# 先 lint 通过再落盘，避免手工转写引入的词法异常。
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
TMP=/home/aw/p11-flaky-probe
mkdir -p "$TMP"
G="$REPO/examples/async_fifo/rtl/async_fifo.sv"
OUT="$TMP/flaky_jitter.sv"

awk '
BEGIN {
    print "// Phase 11 flaky sample (section 11.3-4): one RTL, one seed, one testbench,"
    print "// results really vary from run to run, so the regression store must mark it"
    print "// flaky and refuse a baseline update."
    print "// The planned route (reading an uninitialized reg as X) is NOT reproducible"
    print "// under the locked Verilator 5.050 recipe in COMPAT.md section 9.5: probes in"
    print "// scratch/tools/p11_randprobe*.sh show the default RNG is identical across"
    print "// processes and uninitialized regs fold to 0. Only an external wall-clock"
    print "// entropy source produces genuine instability, so that is what this sample"
    print "// uses. Neither the testbench nor the reference model is modified."
    print "// Branch 0 reproduces rtl/async_fifo.sv, branch 1 reproduces"
    print "// bugs/full_compare.sv, and both behaviors were really measured in Phase 10."
}
/^    \(\* async_reg="true" \*\)/ {
    print
    print "    // Entropy source: wall-clock nanosecond LSB, read back via $readmemh."
    print "    // Probes showed Verilator 5.050 defaults are fully deterministic, so"
    print "    // uninitialized reg / \$urandom / \$random / \$urandom_range cannot"
    print "    // produce real instability here. Only this external source can."
    print "    logic [31:0] jitter_mem [0:0];"
    print "    logic jitter_bit;"
    print "    initial begin"
    print "        jitter_bit = 1'\''b0;"
    print "        if ($system(\"date +%N > jitter.hex\") == 0) begin"
    print "            $readmemh(\"jitter.hex\", jitter_mem);"
    print "            jitter_bit = jitter_mem[0][0];"
    print "        end"
    print "    end"
    next
}
/^            full <= \(wgn == \{~rq2\[AW:AW-1\], rq2\[AW-2:0\]\}\);/ {
    print "            // 0 -> golden grey-code compare, 1 -> bugs/full_compare.sv compare"
    print "            full <= jitter_bit ? (wgn == {~rq2[AW], rq2[AW-1:0]}) : (wgn == {~rq2[AW:AW-1], rq2[AW-2:0]});"
    next
}
{ print }
' "$G" > "$OUT"

echo "== 生成行数=$(wc -l < "$OUT")，与原 golden 差异 =="
diff -u "$G" "$OUT"
timeout 300 docker run --rm -v "$TMP:/work" -w /work cda-eda:6.9 \
    verilator --lint-only -Wall --timing flaky_jitter.sv 2>&1 | grep -E '^%(Error|Warning)' | head -10
echo "lint_rc=${PIPESTATUS[0]}"
