"""历史容器回收的归属判定（供 ``scripts/reclaim_containers.py`` 使用）。

背景：受管 execution 容器（``cda-<job>-a<n>-f<m>``）和一次性 scratch 容器
（``cda-unified-*`` / ``cda-task-*`` / ``cda-h*-*``）都不带 ``--rm``，若进程被
杀掉或清理分支没跑到，就会永久留在 Docker 里。

边界（宁可漏删，绝不错删）：

* 只认明确归属：受管标签、本项目命名前缀、本项目自建镜像（``cda-*``）；
* compose 固定容器（``cda-storage-*`` / ``cda-app-*``）永不入选；
  带 ``com.docker.compose.project`` 标签的容器一律按 compose 托管处理，
  即使镜像名以 ``cda-`` 开头也不入选（``docker start`` 能复活，删掉即丢栈）；
* 不做全局 ``docker system prune``，不认识的一律保留；
* 本模块只做纯选择，不执行任何命令，便于单测。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime

MANAGED_LABEL = "cda.managed"
#: Docker 给 compose 起的容器打的归属标签；有它就不是本项目的一次性沙箱。
COMPOSE_LABEL = "com.docker.compose.project"
OWNED_NAME_PREFIXES = (
    "cda-unified-it-",
    "cda-unified-a-",
    "cda-unified-b-",
    "cda-h-",
    "cda-h9-",
    "cda-task-",
    # scratch/tools/serve_unified_isolated.py 起的一次性隔离栈（mysql/minio）
    "cda-uni-",
    # 手工排障起的一次性数据库实例
    "cda-diag-",
)
#: compose 的固定容器与基础镜像容器：即使满足其它规则也不动。
PROTECTED_NAME_PREFIXES = ("cda-storage-", "cda-app-", "cda-eda-")
PROTECTED_NAMES = frozenset({"cda-app", "cda-storage-mysql", "cda-storage-minio"})

LIVE_STATES = frozenset({"running", "created", "paused", "restarting"})
DEAD_STATES = frozenset({"exited", "dead"})

#: 冻结 Runtime 每次验收都建一个新 vN 标签；旧标签除了占列表没有用途。
FROZEN_IMAGE_REPOSITORY = "cda-eda"
FROZEN_TAG_PREFIX = "unified-frozen-fifo-v"

#: Docker 匿名卷名是 64 位十六进制；只清这种，不碰具名卷（它可能属于别的项目）。
ANONYMOUS_VOLUME = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True)
class ContainerRow:
    """``docker ps -a`` 的一行投影；字段全部来自 Docker 的真实输出。"""

    container_id: str
    name: str
    image: str
    state: str
    managed: bool
    created_at: str = ""
    compose_managed: bool = False

    def recency_key(self) -> datetime:
        text = (self.created_at or "").replace("Z", "+00:00")
        # Docker 输出形如 ``2026-11-29 12:00:00 +0800 CST``：只保留可解析前缀。
        head, _, tail = text.partition(" ")
        for candidate in (text, f"{head}T{tail}".strip(), head):
            try:
                parsed = datetime.fromisoformat(candidate)
            except ValueError:
                continue
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
        return datetime.min.replace(tzinfo=UTC)


@dataclass(frozen=True)
class ReclaimPlan:
    selected: tuple[ContainerRow, ...]
    retained: tuple[ContainerRow, ...]
    running: tuple[ContainerRow, ...]
    owned: tuple[ContainerRow, ...]
    foreign: int

    def describe(self) -> dict[str, object]:
        return {
            "selected": [row.name for row in self.selected],
            "retained": [row.name for row in self.retained],
            "running": [row.name for row in self.running],
            "owned": len(self.owned),
            "foreign": self.foreign,
        }


def ownership(row: ContainerRow) -> str | None:
    """返回归属证据标签；``None`` 表示不属于本项目，绝不入选。"""

    name = row.name
    if name in PROTECTED_NAMES or name.startswith(PROTECTED_NAME_PREFIXES):
        return None
    if row.compose_managed:
        # compose 起的栈（含 cda-app:1.0 的 v3/web 实例）由 compose 生命周期管，
        # 本项目只该用 `docker compose down` 收，不该被回收工具顺手删掉。
        return None
    if row.managed:
        return "label:cda.managed"
    for prefix in OWNED_NAME_PREFIXES:
        if name.startswith(prefix):
            return f"name:{prefix.rstrip('-')}"
    if row.image.startswith("cda-"):
        return "image:cda-*"
    return None


def select_reclaimable(
    rows: list[ContainerRow] | tuple[ContainerRow, ...],
    *,
    include_running: bool = False,
    keep: int = 0,
) -> ReclaimPlan:
    """按归属与状态挑选可删行；``keep`` 只作用于已退出容器（保留最新的 N 个）。"""

    if keep < 0:
        raise ValueError("keep 不能为负数")
    owned = [row for row in rows if ownership(row) is not None]
    running = [row for row in owned if row.state in LIVE_STATES]
    dead = sorted(
        (row for row in owned if row.state in DEAD_STATES),
        key=ContainerRow.recency_key,
        reverse=True,
    )
    retained = tuple(dead[:keep])
    selected = list(dead[keep:])
    if include_running:
        selected.extend(running)
    return ReclaimPlan(
        selected=tuple(selected),
        retained=retained,
        running=tuple(running),
        owned=tuple(owned),
        foreign=len(rows) - len(owned),
    )


@dataclass(frozen=True)
class ImageRow:
    """``docker images`` 的一行投影。"""

    image_id: str
    repository: str
    tag: str

    @property
    def reference(self) -> str:
        return f"{self.repository}:{self.tag}"


def select_superseded_frozen_images(rows: list[ImageRow] | tuple[ImageRow, ...]) -> tuple[ImageRow, ...]:
    """保留版本号最大的 ``unified-frozen-fifo-vN``，其余旧版本入选。

    只认这一族标签；基础镜像（``cda-eda:6.9``）、yaml603 等一律不动。
    """

    family = [
        row
        for row in rows
        if row.repository == FROZEN_IMAGE_REPOSITORY and row.tag.startswith(FROZEN_TAG_PREFIX)
    ]
    if len(family) <= 1:
        return ()

    def version(row: ImageRow) -> int:
        suffix = row.tag[len(FROZEN_TAG_PREFIX):]
        return int(suffix) if suffix.isdigit() else -1

    newest = max(family, key=version)
    return tuple(row for row in family if row is not newest)


def select_orphan_anonymous_volumes(
    names: list[str] | tuple[str, ...],
    *,
    in_use: frozenset[str] = frozenset(),
) -> tuple[str, ...]:
    """只选未被任何容器使用的匿名卷（具名卷永不入选）。"""

    return tuple(sorted(name for name in names if ANONYMOUS_VOLUME.match(name) and name not in in_use))


__all__ = [
    "ANONYMOUS_VOLUME",
    "COMPOSE_LABEL",
    "ContainerRow",
    "DEAD_STATES",
    "FROZEN_IMAGE_REPOSITORY",
    "FROZEN_TAG_PREFIX",
    "ImageRow",
    "LIVE_STATES",
    "OWNED_NAME_PREFIXES",
    "PROTECTED_NAME_PREFIXES",
    "PROTECTED_NAMES",
    "ReclaimPlan",
    "ownership",
    "select_orphan_anonymous_volumes",
    "select_reclaimable",
    "select_superseded_frozen_images",
]