#!/usr/bin/env bash
# 独立取证：用一次性 bootstrap 令牌（从日志读，不落新文件）拉子 Run 的 results.xml，
# 本地重算 SHA-256 并按 expected_tests 判计数；再核对父 Run 仍 FAILED、manifest 未变。
set -uo pipefail
ROOT=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
LOG="$ROOT/scratch/tools/browser-stack.log"
PY=/home/aw/.venvs/cda/bin/python
BASE=http://127.0.0.1:8101/api/v3/workspaces/local/default/dev/runs

PARENT=f9c36224e548410ca5106e58663847c4
CHILD=937b445fa8044d1b89a073d95617e955

TOKEN="$(grep -E '^  cda_lt_' "$LOG" | tail -1 | tr -d ' ')"
if [ -z "$TOKEN" ]; then echo "NO_TOKEN"; exit 3; fi

echo "=== fetch child manifest v4 ==="
curl -s -m 20 -H "Authorization: Bearer $TOKEN" "$BASE/$CHILD/manifests/4" -o "$ROOT/scratch/child_manifest_v4.json"
echo "http saved: $(wc -c < "$ROOT/scratch/child_manifest_v4.json") bytes"

echo "=== fetch child results.xml (raw bytes) ==="
curl -s -m 30 -H "Authorization: Bearer $TOKEN" "$BASE/$CHILD/manifests/4/stages/simulation/artifacts/results" -o "$ROOT/scratch/child_results.xml"
echo "results bytes: $(wc -c < "$ROOT/scratch/child_results.xml")"
echo "local sha256: sha256:$(sha256sum "$ROOT/scratch/child_results.xml" | cut -d' ' -f1)"

echo "=== assess counts + verify against manifest via repo code ==="
PYTHONPATH="$ROOT" "$PY" - "$ROOT/scratch/child_manifest_v4.json" "$ROOT/scratch/child_results.xml" <<'PYEOF'
import json, sys
from app.tools.eda.results_xml import assess_results_bytes
mf = json.load(open(sys.argv[1], encoding="utf-8"))
xml = open(sys.argv[2], "rb").read()
stages = mf.get("stages", [])
sim = next((s for s in stages if s.get("stage_id") == "simulation"), None)
pub = sim.get("publication") if sim else None
res = (pub or {}).get("simulation", {}).get("result", {})
pinned = res.get("checksum")
import hashlib
local = "sha256:" + hashlib.sha256(xml).hexdigest()
counts = assess_results_bytes(xml, expected_tests=7).counts
print("child stage state:", sim.get("state"))
print("child outcome:", (pub or {}).get("outcome"))
print("pinned checksum:", pinned)
print("local  checksum:", local)
print("checksum_match:", pinned == local)
print("counts:", {"tests": counts.tests, "failures": counts.failures, "skipped": counts.skipped})
PYEOF

echo "DONE"
