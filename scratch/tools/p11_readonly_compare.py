"""Phase 11 §11.3-3：对两个真实批次做只读比对（不启动工具、不写库）。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app.persistence.regression_store import RegressionStore  # noqa: E402
from app.storage.artifact_store import ArtifactStore  # noqa: E402

store = RegressionStore(ROOT / "runs" / "regression.db", ArtifactStore(ROOT / "artifacts"))
previous_batch, current_batch = sys.argv[1], sys.argv[2]
previous = store.snapshot(previous_batch)
result = store.compare(current_batch, previous)
print(f"current={current_batch}")
print(f"previous={previous_batch}")
for key in ("new_failures", "fixed", "still_failing", "flaky", "incomparable", "missing"):
    print(f"    {key}={result[key]}")
print(f"    blocked={result['blocked']}")
print(f"    current_cases={len(store.snapshot(current_batch)['cases'])} "
      f"previous_cases={len(previous['cases'])}")
