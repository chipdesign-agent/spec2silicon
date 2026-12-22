"""Phase 11 取证：从批次 JSON 里取 batch_id（避免在 shell 里内联 python）。"""
from __future__ import annotations

import json
import sys

print(json.loads(open(sys.argv[1], encoding="utf-8").read())["batch_id"])
