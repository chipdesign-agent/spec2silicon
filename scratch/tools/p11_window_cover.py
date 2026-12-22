"""Phase 11 §11.3-1 / §11.3-6 取证：只读解析真实批次里的两份证据 + 调试视图。

§11.3-1 的"覆盖真实出错周期"不靠断言文字，而是用归档样本独立重算：
按 FIFO golden 语义（DEPTH=16，写接受条件 wr_en && !full，无读取时 count 单调）
从窗口第一个样本起累计"被接受写入"，找到 count 达到 DEPTH 的周期——
该周期起 full 必须为 1。若窗口内记录的 full 仍为 0，即定位出真实不一致周期，
再核对该周期是否落在窗口跨度内、窗口是否以 recorder 报告的 failure_cycle 结尾。
"""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app.models.artifacts import ArtifactRef  # noqa: E402
from app.storage.artifact_store import ArtifactStore  # noqa: E402
from app.tools.eda.failure_window import load_failure_window  # noqa: E402

DEPTH = 16
store = ArtifactStore(ROOT / "artifacts")
con = sqlite3.connect(ROOT / "runs" / "regression.db")
batch_id = sys.argv[1]
rows = con.execute(
    "SELECT run_id,test_id,status,artifacts FROM run WHERE batch_id=? AND repetition=0"
    " ORDER BY test_id", (batch_id,),
).fetchall()
print(f"batch={batch_id} cases={len(rows)}")
for run_id, test_id, status, raw in rows:
    refs = {key: ArtifactRef.model_validate(value) for key, value in json.loads(raw).items()}
    print(f"\n--- run={run_id} test_id={test_id} status={status}")
    if "evidence_status" in refs:
        payload = json.loads(store.read_bytes(refs["evidence_status"]))
        print(f"    evidence_status={payload}")
    if "debug_context" in refs:
        ctx = json.loads(store.read_bytes(refs["debug_context"]))
        print(f"    debug_context keys={sorted(ctx)}")
        print(f"    waveform={ctx.get('waveform')!r} failure_kind={ctx.get('failure_kind')!r} "
              f"failure_window_samples={len(ctx.get('failure_window', []))} "
              f"cycle_records={len(ctx.get('cycle_records', []))} "
              f"assertion_failures={ctx.get('assertion_failures')} "
              f"changed_files={ctx.get('changed_files')} "
              f"coverage_gaps={ctx.get('coverage_gaps')} "
              f"previous_attempts={ctx.get('previous_attempts')}")
        print(f"    rtl_ref={ctx.get('rtl_ref')}")
        print(f"    spec.ports={[p['name'] for p in ctx['spec']['ports']]}")
    if "failure_window" not in refs:
        print("    NO_FAILURE_WINDOW")
        continue
    window = load_failure_window(store.path_of(refs["failure_window"]))
    cycles = [s.cycle for s in window.samples]
    print(f"    window v{window.schema_version} visibility={window.visibility} "
          f"kind={window.failure_kind} failure_cycle={window.failure_cycle} "
          f"samples={len(cycles)} span=[{cycles[0]}..{cycles[-1]}]")
    accepted = 0
    first_inconsistency: int | None = None
    for sample in window.samples:
        sig = sample.signals
        wr = sig.get("wr_en") or 0
        rd = sig.get("rd_en") or 0
        full = sig.get("full") or 0
        if wr and not full:
            accepted += 1
        if rd and not (sig.get("empty") or 0):
            accepted -= 1
        if accepted >= DEPTH and not full and first_inconsistency is None:
            first_inconsistency = sample.cycle
    print(f"    accepted_writes_at_end={accepted} depth={DEPTH} "
          f"first_inconsistency_cycle={first_inconsistency} "
          f"covered_by_window={first_inconsistency is not None and cycles[0] <= first_inconsistency <= cycles[-1]} "
          f"ends_at_failure={cycles[-1] == window.failure_cycle}")
    if first_inconsistency is not None:
        hit = next(s for s in window.samples if s.cycle == first_inconsistency)
        print(f"    sample@inconsistency={hit.signals}")
