#!/usr/bin/env bash
# Phase 11 §11.3-3：构造"新增失败 / 仍未失败 / 已修复"三类真实比对。
# 依赖步骤 A 的基线批次（out/p11_stepA_golden.json 的 batch_id）。
set -uo pipefail
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
PY=/home/aw/.venvs/cda/bin/python
export EDA_ISOLATION=docker
export EDA_DOCKER_IMAGE=cda-eda:6.9
cd "$REPO" || exit 1

base_batch() { "$PY" -c "import json,sys;print(json.load(open(sys.argv[1]))['batch_id'])" "$1"; }
A=$(base_batch out/p11_stepA_golden.json)
echo "baseline_batch_A=$A"

show() {
  "$PY" - "$1" "$2" <<'PYEOF'
import json, sys
d = json.loads(open(sys.argv[1], encoding="utf-8").read() or "{}")
c = d.get("comparison", {})
print(f"{sys.argv[2]} batch={d.get('batch_id')} baseline_updated={d.get('baseline_updated')}")
for k in ("new_failures", "fixed", "still_failing", "flaky", "incomparable", "missing"):
    print(f"    {k}={c.get(k)}")
print("    blocked=", c.get("blocked"))
PYEOF
}

echo "########## 步骤 B：注入 bug 批次（与 A 比 → new_failures）##########"
timeout 1800 "$PY" scripts/regress.py --design async_fifo --test-id visible --test-id hidden \
  --seed 20261112 --repeats 3 --rtl async_fifo=bugs/full_compare.sv --compare-batch "$A" \
  > out/p11_stepB_bug.json 2> /tmp/p11_stepB.err
echo "regress_exit=$?  (1 = 有失败，符合预期)"
test -s /tmp/p11_stepB.err && { echo '-- stderr --'; head -6 /tmp/p11_stepB.err; }
show out/p11_stepB_bug.json B

echo "########## 步骤 C：同一 bug 再跑一批（与 B 比 → still_failing）##########"
B=$(base_batch out/p11_stepB_bug.json)
timeout 1800 "$PY" scripts/regress.py --design async_fifo --test-id visible --test-id hidden \
  --seed 20261112 --repeats 3 --rtl async_fifo=bugs/full_compare.sv --compare-batch "$B" \
  > out/p11_stepC_bug2.json 2> /tmp/p11_stepC.err
echo "regress_exit=$?  (1 = 有失败，符合预期)"
test -s /tmp/p11_stepC.err && { echo '-- stderr --'; head -6 /tmp/p11_stepC.err; }
show out/p11_stepC_bug2.json C

echo "########## 步骤 D：修复后（golden）批次（与 C 比 → fixed）+ 更新基线 ##########"
C=$(base_batch out/p11_stepC_bug2.json)
timeout 1800 "$PY" scripts/regress.py --design async_fifo --test-id visible --test-id hidden \
  --seed 20261112 --repeats 3 --compare-batch "$C" --update-baseline \
  > out/p11_stepD_fixed.json 2> /tmp/p11_stepD.err
echo "regress_exit=$?  (0 = 无失败)"
test -s /tmp/p11_stepD.err && { echo '-- stderr --'; head -6 /tmp/p11_stepD.err; }
show out/p11_stepD_fixed.json D

echo "########## 步骤 F：同一 golden 范围对基线 A 只读比对（→ 四类全空 = 未变）##########"
D=$(base_batch out/p11_stepD_fixed.json)
"$PY" - "$A" "$D" <<'PYEOF'
import sys
from pathlib import Path
from app.persistence.regression_store import RegressionStore
from app.storage.artifact_store import ArtifactStore

ROOT = Path(".").resolve()
store = RegressionStore(ROOT / "runs" / "regression.db", ArtifactStore(ROOT / "artifacts"))
prev = store.snapshot(sys.argv[1])
cmp = store.compare(sys.argv[2], prev)
print(f"compare(D={sys.argv[2][:24]}..., previous=A={sys.argv[1][:24]}...)")
for k in ("new_failures", "fixed", "still_failing", "flaky", "incomparable", "missing"):
    print(f"    {k}={cmp[k]}")
print("    blocked=", cmp["blocked"])
PYEOF

echo "########## 基线历史 ##########"
"$PY" - <<'PYEOF'
import sqlite3
con = sqlite3.connect("runs/regression.db")
for v, b, ts in con.execute("SELECT version,batch_id,ts FROM baseline ORDER BY version"):
    print(f"  v{v} {b} {ts}")
PYEOF
