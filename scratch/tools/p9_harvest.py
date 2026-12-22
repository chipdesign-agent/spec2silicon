"""Phase 9 记账取证：把真实运行输出里的关键计数抽出来，避免手抄。

只读 ``out/`` 下已落盘的 JSON，不启动任何工具、不改写任何文件。
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "out"


def load(name: str):
    path = OUT / name
    if not path.exists():
        raise SystemExit(f"MISSING {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def brief(ref, field: str) -> str:
    return "" if not ref else str(ref.get(field, ""))


reports = load("p9_formal_fifo_all.json")
print(f"== formal reports: {len(reports)}")
for r in reports:
    hits = r.get("cover_hits") or []
    print(
        f"  task={r.get('tasks')} mode={r.get('mode')} depth={r.get('depth')} "
        f"engine={r.get('engine')} tool={r.get('tool_status')} status={r.get('status')}"
    )
    print(
        f"    assert={r.get('assertion_count')} cover={r.get('cover_count')} "
        f"hits={list(hits)} logs={len(r.get('engine_log_artifacts') or [])} "
        f"traces={len(r.get('trace_artifacts') or [])}"
    )
    print(
        f"    archive files={r.get('archive_files')} bytes={r.get('archive_bytes')} "
        f"complete={r.get('archive_complete')} isolation={r.get('isolation')} "
        f"signoff={r.get('signoff')} pkg={r.get('verification_package')}"
    )
    print(
        f"    rtl={brief(r.get('rtl'), 'filename')} sha={brief(r.get('rtl'), 'checksum')[:16]} "
        f"bundle={str(r.get('bundle_digest'))[:16]} reason={str(r.get('reason'))[:70]}"
    )

mutants = load("p9_mutant_formal.json")
print(f"== mutants: {len(mutants)}")
for m in mutants:
    print(
        f"  {m.get('mutant')} tool={m.get('tool_status')} status={m.get('status')} "
        f"assert={m.get('assertions')} cover={m.get('covers')} "
        f"files={m.get('archive_files')} bytes={m.get('archive_bytes')} "
        f"vcd={m.get('vcd')} traces={len(m.get('traces') or [])} "
        f"reason={str(m.get('reason'))[:70]}"
    )

probe = load("p9_probe_environment.json")
print("== probe environment")
for key in ("formal_status", "backend_status", "solver", "isolation", "image", "combination_verified"):
    print(f"  {key} = {probe.get(key)}")
items = probe.get("items") or {}
for name in sorted(items):
    rec = items[name]
    if isinstance(rec, dict):
        print(f"  item {name}: status={rec.get('status')} exit={rec.get('exit_code')} "
              f"detail={str(rec.get('detail') or rec.get('version') or '')[:60]}")
    else:
        print(f"  item {name}: {str(rec)[:80]}")

reg = load("p9_compat_register.json")
print("== compat register")
for key in ("status", "isolation", "image", "captured_at", "combination_verified", "evidence"):
    print(f"  {key} = {reg.get(key)}")
for row in reg.get("probes", []):
    print(f"  probe {row.get('key')}: {row.get('status')} exit={row.get('exit')} "
          f"argv={row.get('argv')} head={str(row.get('head'))[:60]}")
