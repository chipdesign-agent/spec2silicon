"""Phase 11 取证：打印一个 regress 批次的四类比对结果。"""
from __future__ import annotations

import json
import sys

data = json.loads(open(sys.argv[1], encoding="utf-8").read() or "{}")
cmp = data.get("comparison", {})
print(f"[{sys.argv[2]}] batch={data.get('batch_id')} baseline_updated={data.get('baseline_updated')}")
for key in ("new_failures", "fixed", "still_failing", "flaky", "incomparable", "missing"):
    print(f"    {key}={cmp.get(key)}")
print(f"    blocked={cmp.get('blocked')}")
