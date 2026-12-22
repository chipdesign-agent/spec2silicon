#!/bin/bash
# P13 取证：① cocotb/Verilator 配方是否把 DUT 内部信号暴露给 VPI；② 正式回归跑哪些 suite。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1

echo "===== 1. cocotb Verilator 配方的 public/VPI 参数 ====="
for py in "$HOME/.venvs/cda/bin/python" python3; do
    mk=$("$py" -c 'import cocotb,os;print(os.path.join(os.path.dirname(cocotb.__file__),"share","makefiles","simulators"))' 2>/dev/null || true)
    if [ -n "${mk:-}" ] && [ -d "$mk" ]; then
        echo "-- 找到 $mk"
        grep -n 'public\|--vpi\|COMPILE_ARGS' "$mk/Makefile.verilator" | head -20
        break
    fi
done
[ -z "${mk:-}" ] && echo "（宿主无 cocotb，需在容器内取证）"

echo
echo "===== 2. scripts/regress.py 的 suite / design 选择 ====="
grep -n 'suite\|SUITE\|design\|DESIGN' scripts/regress.py | head -40

echo
echo "===== 3. 回归服务里 cycle_trace / evidence_status 的接线 ====="
grep -n 'cycle_trace\|evidence_status\|failure_window' app/regression/service.py | head -30
