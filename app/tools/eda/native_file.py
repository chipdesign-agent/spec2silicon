"""容器内原生证据文件读取。

受管 EDA 镜像只装工具链，不装宿主数据库驱动（pymysql/minio），所以这里必须
保持极小的导入闭包：任何 ``app.design`` / ``app.persistence`` 依赖都会让
``python -m app.tools.eda.job_advanced`` 在导入期崩溃，而不是如实返回
NOT_INSTALLED。
"""

from __future__ import annotations

from pathlib import Path

from app.errors import SimulationResultError
from app.tools.eda.results_xml import MAX_XML_BYTES


def read_native_file(root: Path, name: str, *, limit: int = MAX_XML_BYTES) -> bytes:
    """只读本次独占工作区的固定文件，拒绝链接、空文件和越限。"""
    path = root / name
    if (
        root.is_symlink()
        or path.is_symlink()
        or not path.is_file()
        or path.resolve().parent != root.resolve()
    ):
        raise SimulationResultError("原生证据缺失或路径不安全")
    with path.open("rb") as handle:
        data = handle.read(limit + 1)
    if not 0 < len(data) <= limit:
        raise SimulationResultError("原生证据为空或越限")
    return data
