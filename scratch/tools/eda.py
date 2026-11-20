"""持久化 EDA 入口：探测、综合、电路图与演示后端。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.tools.eda.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
