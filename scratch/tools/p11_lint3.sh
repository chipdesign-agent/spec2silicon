#!/usr/bin/env bash
# 二分定位 flaky 样本的语法错误来源：initial/$system 块 vs 三态 full 赋值。
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
TMP=/home/aw/p11-flaky-probe
rm -rf "$TMP"; mkdir -p "$TMP"
G="$REPO/examples/async_fifo/rtl/async_fifo.sv"

# A: golden + initial 熵源块（不改 full 判定）
awk 'NR==1{print; next} /^    localparam/{
  print; print "    logic [31:0] jitter_mem [0:0];";
  print "    logic jitter_bit;";
  print "    initial begin";
  print "        jitter_bit = 1'\''b0;";
  print "        if ($system(\"date +%N > jitter.hex\") == 0) begin";
  print "            $readmemh(\"jitter.hex\", jitter_mem);";
  print "            jitter_bit = jitter_mem[0][0];";
  print "        end";
  print "    end";
  next} {print}' "$G" > "$TMP/variantA.sv"

# B: golden + 三态 full 判定（不加 initial）
sed 's|full <= (wgn == {~rq2\[AW:AW-1\], rq2\[AW-2:0\]});|full <= jitter_sel ? (wgn == {~rq2[AW], rq2[AW-1:0]}) : (wgn == {~rq2[AW:AW-1], rq2[AW-2:0]});|' "$G" > /tmp/b0.sv
sed 's|    (\* async_reg="true" \*) logic \[AW:0\] rq1, rq2, wq1, wq2;|    (* async_reg="true" *) logic [AW:0] rq1, rq2, wq1, wq2;\n    logic jitter_sel = 1'\''b0;|' /tmp/b0.sv > "$TMP/variantB.sv"

for v in A B; do
    echo "=== variant$v ==="
    grep -nE 'jitter|initial|readmemh' "$TMP/variant$v.sv"
    timeout 300 docker run --rm -v "$TMP:/work" -w /work cda-eda:6.9 \
        verilator --lint-only -Wall --timing "variant$v.sv" 2>&1 | head -12
    echo "variant${v}_rc=${PIPESTATUS[0]}"
done
