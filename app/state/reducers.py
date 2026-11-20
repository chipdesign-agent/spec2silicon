"""State reducer（AGENTS.md：``artifacts`` 与历史记录使用 reducer 追加）。"""

from __future__ import annotations

from collections.abc import Callable, Iterable

from app.models.artifacts import ArtifactRef


def merge_artifacts(left: Iterable[ArtifactRef], right: Iterable[ArtifactRef]) -> list[ArtifactRef]:
    """按 ``uri`` 去重追加，保留首次出现顺序。

    同一 run 内同名 Artifact 的不同版本 uri 不同，因此不会被误合并；
    重复写入同一版本的场景（节点重放）则不会产生重复条目。
    """
    merged: list[ArtifactRef] = []
    seen: set[str] = set()
    for ref in list(left or []) + list(right or []):
        key = ref.uri
        if key in seen:
            continue
        seen.add(key)
        merged.append(ref)
    return merged


def append_unique[T](
    key: Callable[[T], str],
) -> Callable[[list[T], list[T]], list[T]]:
    """生成"按业务键去重追加"的 reducer。"""

    def reducer(left: Iterable[T], right: Iterable[T]) -> list[T]:
        merged: list[T] = []
        seen: set[str] = set()
        for item in list(left or []) + list(right or []):
            item_key = key(item)
            if item_key in seen:
                continue
            seen.add(item_key)
            merged.append(item)
        return merged

    return reducer


def last_write_wins[T](left: T, right: T) -> T:
    """标量字段的默认语义：新值覆盖旧值（节点返回 None 表示"不修改"）。"""
    return left if right is None else right
