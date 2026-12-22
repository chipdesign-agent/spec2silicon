#!/usr/bin/env bash
# Phase 11 §11.3-4 前置取证（第二轮）：默认种子已证确定性；
# 现在查 $random(0)（IEEE：seed=0 表示随机种子）与 $urandom 在**不给 +verilator+seed** 时是否真会变。
set -uo pipefail
docker run --rm --network=none cda-eda:6.9 bash -lc '
mkdir -p /tmp/r2 && cd /tmp/r2
cat > t.sv <<"EOF"
module t;
  int a;
  int sd0;
  int sd4660;
  initial begin
    sd0 = 0; sd4660 = 4660;
    a = $random(sd0);     $display("CALL1 random(seed=0)=%0h", a);
    a = $random(sd0);     $display("CALL2 random(seed=0)=%0h", a);
    a = $random(sd4660);  $display("CALL3 random(seed=4660)=%0h", a);
    $display("CALL4 urandom=%0h urandom_range=%0d", $urandom, $urandom_range(0,1000));
  end
endmodule
EOF
verilator --binary -j 1 --timing t.sv --top-module t > build.log 2>&1
if [ ! -x obj_dir/Vt ]; then echo "BUILD_FAILED"; tail -8 build.log; exit 0; fi
for i in 1 2 3; do echo "--- 进程 $i ---"; ./obj_dir/Vt 2>/dev/null | grep CALL; done
'
