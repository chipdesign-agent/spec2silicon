"""Phase 11 §11.3-1 取证：从真实批次里找出带 failure_window/cycle_trace 的运行，
把两份契约的原生内容读回来，核对窗口是否覆盖真实出错周期。

不重跑仿真，只解析 regression.db 已登记的 ArtifactRef。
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
from app.tools.eda.cycle_trace import load_cycle_trace  # noqa: E402
from app.tools.eda.failure_window import load_failure_window  # noqa: E402

store = ArtifactStore(ROOT / "artifacts")
con = sqlite3.connect(ROOT / "runs" / "regression.db")
only_batch = sys.argv[1] if len(sys.argv) > 1 else None
rows = con.execute(
    "SELECT batch_id,run_id,design,test_id,status,artifacts FROM run"
    " WHERE test_id='visible' ORDER BY rowid DESC LIMIT 400"
).fetchall()
if only_batch:
    rows = [row for row in rows if row[0] == only_batch]
found = 0
for batch_id, run_id, design, test_id, status, raw in rows:
    refs = json.loads(raw)
    if "failure_window" not in refs and "cycle_trace" not in refs:
        continue
    found += 1
    print(f"\n=== batch={batch_id} run={run_id} design={design} status={status}")
    print(f"    ref_keys={sorted(refs)}")
    for key, value in sorted(refs.items()):
        ref = ArtifactRef.model_validate(value)
        try:
            store.verify(ref)
            ok = "verify_ok"
        except Exception as exc:  # noqa: BLE001 - 取证需要报告任何一条失败
            ok = f"verify_FAIL:{exc}"
        print(f"    {key:<16} {ref.kind.value:<12} v{ref.version} "
              f"{ref.checksum[:18]}… {ok}")
    window = None
    trace = None
    if "failure_window" in refs:
        window = load_failure_window(store.path_of(ArtifactRef.model_validate(refs["failure_window"])))
    if "cycle_trace" in refs:
        trace = load_cycle_trace(store.path_of(ArtifactRef.model_validate(refs["cycle_trace"])))
    if window is not None:
        cycles = [s.cycle for s in window.samples]
        names = sorted({name for s in window.samples for name in s.signals})
        print(f"    FAILURE_WINDOW v{window.schema_version} visibility={window.visibility}"
              f" kind={window.failure_kind} failure_cycle={window.failure_cycle}"
              f" samples={len(cycles)} span=[{cycles[0]}..{cycles[-1]}]"
              f" contiguous={cycles == list(range(cycles[0], cycles[0] + len(cycles)))}"
              f" ends_at_failure={cycles[-1] == window.failure_cycle}")
        print(f"    signals={names}")
        for sample in window.samples[-3:]:
            print(f"      cycle={sample.cycle} domain={sample.domain} {sample.signals}")
    if trace is not None:
        cycles = [r.cycle for r in trace.cycles]
        print(f"    CYCLE_TRACE v{trace.schema_version} visibility={trace.visibility}"
              f" failure_cycle={trace.failure_cycle} records={len(cycles)}"
              f" span=[{cycles[0]}..{cycles[-1]}] ends_at_failure={cycles[-1] == trace.failure_cycle}")
        last = trace.cycles[-1]
        print(f"      last.inputs={last.inputs}")
        print(f"      last.observed={last.observed}")
    if found >= 6:
        break
print(f"\nscanned={len(rows)} with_evidence={found}")
