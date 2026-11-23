"""远程存储后端协议。

分层（用户明确要求）：**元信息进 MySQL，文件字节进 MinIO**。

这里只定义"字节怎么进出对象存储"。元信息索引见
:mod:`app.persistence.artifact_index`。

本地文件系统仍是工作层：``path_of()`` 有 6 处硬依赖（regression、schematic、
v2 nodes 直接读本地路径），所以 MinIO 定位为**权威副本**，本地目录是同构缓存
（key 与 ``ArtifactRef.relative_path`` 完全一致，删除本地可重建）。
"""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class ArtifactRemoteBackend(Protocol):
    """对象存储后端。``key`` 一律是 ``<run_id>/<name>/v<NNNN>/<filename>``。"""

    @property
    def name(self) -> str:
        """后端名，写进 health 与日志。"""
        ...

    def put(self, key: str, data: bytes, *, media_type: str) -> None:
        """写入对象；失败必须抛异常（不得静默丢弃）。"""
        ...

    def get(self, key: str) -> bytes:
        """读取对象；不存在时抛 :class:`ArtifactNotFoundError`。"""
        ...

    def exists(self, key: str) -> bool:
        ...

    # 可选能力：重建元信息索引时用来列举 ``meta.json``。
    # 不实现不会影响读写；此时 ``ArtifactStore.rebuild_index()`` 返回明确的
    # 配置错误，而不是 AttributeError。
    def list_prefix(self, prefix: str) -> list[tuple[str, int]]:
        """列举前缀下的 ``(key, size_bytes)``。"""
        ...

    def probe(self) -> dict[str, Any]:
        """探测可用性，返回可直接进 ``/health`` 的字典（不得含密钥）。"""
        ...
