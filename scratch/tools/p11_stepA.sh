#!/usr/bin/env bash
# Phase 11 §11.3-5 / §11.2-4：建立真实基线（runs/baseline.json 此前不存在，baseline 表 0 行）。
# 用 async_fifo（每套 1 个用例）作为最小可重复范围，真实跑 3 次全绿后 promote。
set -uo pipefail
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
PY=/home/aw/.venvs/cda/bin/python
export EDA_ISOLATION=docker
export EDA_DOCKER_IMAGE=cda-eda:6.9
cd "$REPO" || exit 1
echo "########## 步骤 A：golden 批次 + 更新基线 ##########"
timeout 1800 "$PY" scripts/regress.py --design async_fifo --test-id visible \
  --test-id hidden --seed 20261112 --repeats 3 --update-baseline \
  > out/p11_stepA_golden.json 2> /tmp/p11_stepA.err
rc=$?
echo "regress_exit=$rc"
test -s /tmp/p11_stepA.err && { echo '-- stderr --'; head -12 /tmp/p11_stepA.err; }
"$PY" - <<'PYEOF'
import json, pathlib
p = pathlib.Path("out/p11_stepA_golden.json")
if p.stat().st_size:
    d = json.loads(p.read_text(encoding="utf-8"))
    c = d.get("comparison", {})
    print("batch_id=", d.get("batch_id"))
    print("baseline_updated=", d.get("baseline_updated"), "isolation=", d.get("isolation"))
    print("comparison=", {k: v for k, v in c.items()})
PYEOF
echo "########## runs/baseline.json ##########"
ls -la runs/baseline.json 2>&1 | head -3
python3 - <<'PYEOF'
import json, pathlib
p = pathlib.Path("runs/baseline.json")
if not p.is_file():
    print("BASELINE_JSON_MISSING")
else:
    d = json.loads(p.read_text(encoding="utf-8"))
    print("baseline batch_id=", d.get("batch_id"), "repeats=", d.get("repeats"))
    for key, e in sorted(d.get("cases", {}).items()):
        arts = {r["run_id"][:20]: sorted(r["artifacts"]) for r in e["runs"]}
        print(f"  case={key} status={e['status']} flaky={e['flaky']} "
              f"checksum_test={str(e['checksum_test'])[:18]} checksum_rtl={str(e['checksum_rtl'])[:18]}")
        print(f"    runs={len(e['runs'])} artifact_keys={sorted({k for r in e['runs'] for k in r['artifacts']})}")
PYEOF
