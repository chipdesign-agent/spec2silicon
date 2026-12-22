#!/usr/bin/env bash
# Phase 11 §11.3-4 前置取证：本机锁定的 Verilator 配方里到底有没有真实的不确定性来源。
# 只做最小独立实验（不进回归、不落仓库），结论决定 flaky 样本怎么写。
set -uo pipefail
docker run --rm --network=none cda-eda:6.9 bash -lc '
mkdir -p /tmp/r && cd /tmp/r
cat > t.sv <<"EOF"
module t;
  logic [7:0] uninit;
  initial begin
    $display("PROBE urandom=%0h random=%0h uninit=%b", $urandom, $random, uninit);
  end
endmodule
EOF
verilator --binary -j 1 --timing t.sv --top-module t > build.log 2>&1
if [ ! -x obj_dir/Vt ]; then echo "VERILATOR_BINARY_BUILD_FAILED"; tail -5 build.log; exit 0; fi
echo "===== 同一二进制连续三次启动（默认种子） ====="
./obj_dir/Vt
./obj_dir/Vt
./obj_dir/Vt
echo "===== 显式 +verilator+seed+0 两次 ====="
./obj_dir/Vt +verilator+seed+0
./obj_dir/Vt +verilator+seed+0
echo "===== verilator --version ====="
verilator --version
'
