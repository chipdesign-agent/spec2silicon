"""v2 运行存储的兼容导出入口；SQLite 运行路径已下线。

保留模块路径仅为避免旧导入立即崩溃。运行记录由
:class:`app.persistence.run_store.MySqlRunStore` 承载，旧 ``V2RunStore(path)``
调用不再提供：请注入 MySQL ``PlatformDatabase`` 或测试用 ``MemoryRunStore``。
旧 SQLite 只通过 ``app.persistence.run_archive`` 只读归档，不导入、不作为运行数据源。
"""

from __future__ import annotations

from app.models.run_record import ACTIVE_STATUSES, RunRecord, TERMINAL_STATUSES
from app.persistence.platform_db import SCHEMA_VERSION
from app.persistence.run_store import MySqlRunStore

#: 兼容旧符号名；构造参数已改为 PlatformDatabase，不再接受 SQLite 路径。
V2RunStore = MySqlRunStore

__all__ = [
    "ACTIVE_STATUSES",
    "RunRecord",
    "SCHEMA_VERSION",
    "TERMINAL_STATUSES",
    "V2RunStore",
]
