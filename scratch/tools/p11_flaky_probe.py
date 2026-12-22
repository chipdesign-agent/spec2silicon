"""Phase 11 §11.3-4 取证：从 regression.db 读回真实不稳定批次的逐次状态与 flaky 判定。

按 flaky_jitter.sv 的 sha256 反查 checksum_rtl，避免依赖 stdout 里丢失的 batch_id。
"""
from __future__ import annotations

import hashlib
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app.persistence.regression_store import RegressionStore  # noqa: E402
from app.storage.artifact_store import ArtifactStore  # noqa: E402

raw = (ROOT / "examples" / "async_fifo" / "bugs" / "flaky_jitter.sv").read_bytes()
target = "sha256:" + hashlib.sha256(raw).hexdigest()
con = sqlite3.connect(ROOT / "runs" / "regression.db")
batches = con.execute(
    "SELECT DISTINCT b.batch_id, b.completed, b.repeats, b.ts FROM batch b"
    " JOIN run r ON r.batch_id=b.batch_id WHERE r.checksum_rtl=? ORDER BY b.ts",
    (target,),
).fetchall()
print(f"flaky_rtl_checksum={target}")
print(f"matching_batches={len(batches)}")
for batch_id, completed, repeats, ts in batches:
    rows = con.execute(
        "SELECT test_id,repetition,status,tests,failures,signature FROM run"
        " WHERE batch_id=? ORDER BY test_id,repetition",
        (batch_id,),
    ).fetchall()
    print(f"\nbatch={batch_id} ts={ts} completed={completed} repeats={repeats} rows={len(rows)}")
    for test_id, repetition, status, tests, failures, signature in rows:
        print(f"  {test_id:<7} rep={repetition} status={status:<5}"
              f" tests={tests} failures={failures} sig={signature[:12]}")
    sigs: dict[str, set[str]] = {}
    for test_id, _, _, _, _, signature in rows:
        sigs.setdefault(test_id, set()).add(signature)
    print(f"  distinct_signatures={ {k: len(v) for k, v in sigs.items()} }")

store = RegressionStore(ROOT / "runs" / "regression.db", ArtifactStore(ROOT / "artifacts"))
for batch_id, completed, _, _ in batches[-1:]:
    if not completed:
        print("BATCH_NOT_SEALED")
        continue
    snap = store.snapshot(batch_id)
    for key, entry in sorted(snap["cases"].items()):
        print(f"snapshot case={key} status={entry['status']} flaky={entry['flaky']} "
              f"runs={len(entry['runs'])} distinct_status="
              f"{sorted(set(entry['statuses']))}")
    cmp_result = store.compare(batch_id, store.latest_baseline())
    print(f"compare_vs_baseline flaky={cmp_result['flaky']} "
          f"new_failures={cmp_result['new_failures']} blocked={cmp_result['blocked']}")
