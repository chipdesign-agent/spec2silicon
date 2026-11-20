"""持久化形式维护入口：显式选择探测或固定任务，不在导入时执行。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.tools.eda.cli import main as eda_main


def main() -> int:
    arguments = sys.argv[1:]
    if arguments and arguments[0] == "probe":
        return eda_main(arguments)
    return eda_main(["formal", *arguments])


if __name__ == "__main__":
    raise SystemExit(main())
