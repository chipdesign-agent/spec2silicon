"""平台存储管理命令的稳定薄入口。"""

from __future__ import annotations

from app.persistence.migrate import cli

if __name__ == "__main__":
    raise SystemExit(cli())
