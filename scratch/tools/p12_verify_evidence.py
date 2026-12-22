#!/bin/bash
# 取证：Phase 12 后端真实产物的 checksum 可校验性 + 每个数值的原始报告行。
set -uo pipefail
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
cd "$REPO" || exit 1
~/.venvs/cda/bin/python - <<'PY'
import json
from app.storage.artifact_store import ArtifactStore

d = json.load(open("out/p12_backend.json"))
store = ArtifactStore.default()

print("status =", d["status"], "| isolation =", d["isolation"],
      "| signoff =", d["signoff"])
bad = []
for name, ref in sorted(d["artifacts"].items()):
    try:
        store.verify(ref)
        ok = "OK"
    except Exception as exc:  # noqa: BLE001
        ok, bad = f"FAIL {exc}", bad + [name]
    print(f"  {name:22s} {ref['filename']:22s} size={ref['size_bytes']:>9} "
          f"sha256={ref['checksum'][:16]}… verify={ok}")
print("verify failures:", bad or "none")

print("\n=== 数值与原始行 ===")
ev = d["evidence"]
for field in ("area_um2", "wns_ns", "drc_violations"):
    e = ev[field]
    ref = d["artifacts"][e["artifact"]]
    text = store.read_text(ref).splitlines()[e["line"]]
    print(f"{field} = {d[field]}")
    print(f"  <- {e['artifact']}:{e['line'] + 1}: {text!r}")

print("\n=== 步骤标记原始行（report_flow.rpt / report_gds.rpt） ===")
for key, e in sorted(ev.items()):
    if key.startswith("flow_steps.") or key in {"pdk", "signoff", "time_unit"}:
        text = store.read_text(d["artifacts"][e["artifact"]]).splitlines()[e["line"]]
        print(f"  {e['artifact']}:{e['line'] + 1}: {text!r}")
PY
