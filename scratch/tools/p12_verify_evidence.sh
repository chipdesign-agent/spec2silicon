#!/bin/bash
# 取证：Phase 12 后端真实产物 —— checksum 可校验 + 每个数值定位到原始报告行。
set -uo pipefail
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
cd "$REPO" || exit 1
~/.venvs/cda/bin/python - <<'PY'
import json

from app.models.artifacts import ArtifactRef
from app.runtime.workspace import repository_root
from app.storage.factory import StorageSettings

d = json.load(open("out/p12_backend.json"))
store = StorageSettings.from_env().build_store(repository_root() / "artifacts")

print("status =", d["status"], "| isolation =", d["isolation"],
      "| signoff =", d.get("signoff"))
bad = []
for name, raw in sorted(d["artifacts"].items()):
    ref = ArtifactRef.model_validate(raw)
    try:
        store.verify(ref)
        ok = "OK"
    except Exception as exc:  # noqa: BLE001
        ok, bad = f"FAIL {exc}", bad + [name]
    print(f"  {name:20s} {ref.filename:20s} size={ref.size_bytes:>9} "
          f"sha256={ref.checksum[:16]}.. verify={ok}")
print("verify failures:", bad or "none")

print("\n=== 数值与原始行 ===")


def ref_of(e):
    raw = e["artifact"]
    return ArtifactRef.model_validate(raw if isinstance(raw, dict) else d["artifacts"][raw])


def raw_line(e):
    """按 evidence 里的 1-based 行号回到 artifact 原文，核对登记的 text 未被篡改。"""
    lines = store.read_text(ref_of(e)).splitlines()
    return lines[e["line"] - 1], lines[e["line"] - 1] == e["text"]


ev = d["evidence"]
for field in ("area_um2", "wns_ns", "drc_violations"):
    e = ev[field]
    text, same = raw_line(e)
    print(f"{field} = {d[field]}")
    print(f"  <- {ref_of(e).filename}:{e['line']}: {text!r}  text_matches={same}")

print("\n=== 标记行原文 ===")
for key, e in sorted(ev.items()):
    if key.startswith("flow_steps.") or key in {"pdk", "signoff", "time_unit"}:
        text, same = raw_line(e)
        print(f"  {key} <- {ref_of(e).filename}:{e['line']}: {text!r}  matches={same}")

print("\n=== report_flow.rpt 全文 ===")
ref = ArtifactRef.model_validate(d["artifacts"]["report_flow.rpt"])
print(store.read_text(ref))
print("=== report_gds.rpt 全文 ===")
ref = ArtifactRef.model_validate(d["artifacts"]["report_gds.rpt"])
print(store.read_text(ref))
PY
