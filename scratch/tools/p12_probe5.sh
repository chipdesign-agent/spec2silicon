#!/bin/bash
# Phase 12 取证第 5 步：独立重算 phase12-work 内产物的 sha256，与 PROGRESS 登记值比对（只读）。
set -u
docker run --rm --network=none -v phase12-work:/pw:ro --entrypoint sh openroad/orfs:latest -c '
R=/pw/results/sky130hd/fifo/base
L=/pw/logs/sky130hd/fifo/base
D=/pw/reports/sky130hd/fifo/base
for f in "$R/6_final.gds" "$R/6_final.def" "$R/6_final.v" "$R/6_final.spef" "$R/6_final.odb" "$R/6_final.sdc" "$L/6_report.json" "$D/5_route_drc.rpt"; do
  [ -f "$f" ] && sha256sum "$f" | awk "{printf \"%s  %s\n\", substr(\$1,1,16), \$2}"
done
echo "--- 6_final.log 里 GDS 产出来自哪个工具 ---"
grep -inE "write_gds|gds_stream|klayout" "$L/6_final.log" 2>/dev/null | head -10
echo "--- 6_final.log 步骤标记 ---"
grep -nE "^.*\[INFO " "$L/6_final.log" 2>/dev/null | head -25
' 2>&1
echo
echo "=== PROGRESS.md 登记值 ==="
echo "gds  6e045ffda6c482a9 / def b71c951b386ac3d5 / v aed84b744251be58 / report 0b5b26df8bff7c2e"
echo
echo "=== 6_report.json 关键字段（不重新解读，仅取原值） ==="
docker run --rm --network=none -v phase12-work:/pw:ro --entrypoint sh openroad/orfs:latest -c '
for py in python3 /opt/orfs-python/bin/python3; do command -v "$py" >/dev/null 2>&1 && break; done
"$py" - <<PY
import json
p="/pw/logs/sky130hd/fifo/base/6_report.json"
d=json.load(open(p))
for k in sorted(d):
    if k.startswith("finish__") and any(s in k for s in ("area","utilization","count","setup__ws","hold__ws","fmax","power__total","errors","warnings")):
        print(k, "=", d[k])
PY' 2>&1 | head -25
