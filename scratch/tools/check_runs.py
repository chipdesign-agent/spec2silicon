"""只读查看 v2 运行库状态分布（启动服务前确认不会改写活动记录）。"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path


def main() -> int:
    db = Path(sys.argv[1])
    if not db.is_file():
        print(f"{db} 不存在")
        return 0
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        rows = con.execute(
            "SELECT status, COUNT(*) FROM runs GROUP BY status ORDER BY status"
        ).fetchall()
    finally:
        con.close()
    print(f"{db}: " + ", ".join(f"{status}={count}" for status, count in rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
