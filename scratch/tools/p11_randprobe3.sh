#!/usr/bin/env bash
# Phase 11 §11.3-4 前置取证（第三轮）：X 与 RNG 都已证确定性；
# 验证是否存在**真实可用**的不确定性来源（RTL 侧运行时读外部文件），
# 用于构造"故意不稳定"样本。若仍确定，则 §11.3-4 规定的 X 路线在本锁定配方下不可复现，必须如实记录。
set -uo pipefail
docker run --rm --network=none cda-eda:6.9 bash -lc '
mkdir -p /tmp/r3 && cd /tmp/r3
cat > t.sv <<"EOF"
module t;
  logic [31:0] mem [0:0];
  logic [31:0] a;
  integer fd, code;
  initial begin
    code = $system("date +%N > /tmp/r3/ns.hex");
    $display("SYSTEM_RC=%0d", code);
    $readmemh("/tmp/r3/ns.hex", mem);
    a = mem[0];
    $display("EXTERN=%0h", a);
    fd = $fopen("/tmp/r3/ns.hex", "r");
    if (fd != 0) begin
      a = 0;
      code = $fscanf(fd, "%h", a);
      $display("FSCAN=%0d/%0h", code, a);
      $fclose(fd);
    end
  end
endmodule
EOF
verilator --binary -j 1 --timing t.sv --top-module t > build.log 2>&1
if [ ! -x obj_dir/Vt ]; then echo "BUILD_FAILED"; tail -12 build.log; exit 0; fi
for i in 1 2 3; do echo "--- 进程 $i ---"; ./obj_dir/Vt 2>&1 | grep -E "SYSTEM_RC|EXTERN|FSCAN|%Error" | head -6; done
'
