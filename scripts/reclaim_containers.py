"""回收本项目遗留的 Docker 容器（默认只预览，不删任何东西）。

背景：受管 execution 容器和一次性 scratch 容器按设计不带 ``--rm``，
进程被中断或清理分支没跑到时会永久留在 Docker 里。本脚本给出一个
**受限**的运维入口：只处理归属明确的容器，不做全局 prune。

用法（需要能访问 Docker 的 Linux/WSL 环境）::

    python scripts/reclaim_containers.py                        # 只统计和列出
    python scripts/reclaim_containers.py --apply                # 删除已退出容器
    python scripts/reclaim_containers.py --apply --keep 3
    python scripts/reclaim_containers.py --apply --include-running
    python scripts/reclaim_containers.py --images --apply       # 旧 frozen-fifo vN 标签
    python scripts/reclaim_containers.py --volumes --apply      # 未使用的匿名卷

归属规则见 ``app/sandbox/reclaim.py``：受管标签、本项目命名前缀、
``cda-*`` 自建镜像；``cda-storage-*`` / ``cda-app-*`` 与带
``com.docker.compose.project`` 标签的 compose 容器永不入选。
具名卷永不删除；镜像只删同一 family 的旧 vN 标签，不全局 prune。
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.sandbox.reclaim import (  # noqa: E402
    COMPOSE_LABEL,
    MANAGED_LABEL,
    ContainerRow,
    ImageRow,
    ReclaimPlan,
    select_orphan_anonymous_volumes,
    select_reclaimable,
    select_superseded_frozen_images,
)

DOCKER_TIMEOUT_S = 60
PREVIEW_LIMIT = 20


def _docker(args: Sequence[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["docker", *args],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=DOCKER_TIMEOUT_S,
    )


def _labels(raw: object) -> dict[str, str]:
    if not isinstance(raw, str):
        return {}
    pairs: dict[str, str] = {}
    for item in raw.split(","):
        key, sep, value = item.partition("=")
        if sep:
            pairs[key.strip()] = value.strip()
    return pairs


def load_rows() -> list[ContainerRow]:
    completed = _docker(["ps", "-a", "--format", "{{json .}}"])
    if completed.returncode != 0:
        raise RuntimeError(
            "docker ps 失败（Docker daemon 是否在运行？）："
            f"exit={completed.returncode} {completed.stderr.strip()[:200]}"
        )
    rows: list[ContainerRow] = []
    for line in completed.stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            continue
        labels = _labels(payload.get("Labels"))
        if 'cda.job' in labels or 'cda.fencing' in labels:
            # 企业实例只能通过带租约与归档核验的回收器处理。
            continue
        rows.append(
            ContainerRow(
                container_id=str(payload.get("ID", "")),
                name=str(payload.get("Names", "")),
                image=str(payload.get("Image", "")),
                state=str(payload.get("State", "")).lower(),
                managed=labels.get(MANAGED_LABEL) == "1",
                created_at=str(payload.get("CreatedAt", "")),
                compose_managed=COMPOSE_LABEL in labels,
            )
        )
    return rows


def load_images() -> list[ImageRow]:
    completed = _docker(["images", "--format", "{{json .}}"])
    if completed.returncode != 0:
        raise RuntimeError(f"docker images 失败：exit={completed.returncode}")
    rows: list[ImageRow] = []
    for line in completed.stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            continue
        tag = str(payload.get("Tag", ""))
        repository = str(payload.get("Repository", ""))
        if tag in {"", "<none>"} or repository in {"", "<none>"}:
            continue
        rows.append(
            ImageRow(image_id=str(payload.get("ID", "")), repository=repository, tag=tag)
        )
    return rows


def load_orphan_anonymous_volumes() -> tuple[str, ...]:
    """``dangling=true`` 已是“未被任何容器使用”，再限定为 64 位十六进制匿名名。"""

    completed = _docker(["volume", "ls", "-f", "dangling=true", "-q"])
    if completed.returncode != 0:
        raise RuntimeError(f"docker volume ls 失败：exit={completed.returncode}")
    names = [line.strip() for line in completed.stdout.splitlines() if line.strip()]
    return select_orphan_anonymous_volumes(names)


def _print_plan(plan: ReclaimPlan, *, apply: bool) -> None:
    mode = "APPLY" if apply else "DRY-RUN"
    print(f"mode: {mode}")
    print(f"owned: {len(plan.owned)}  foreign(ignored): {plan.foreign}")
    print(f"will remove: {len(plan.selected)}  kept(exited): {len(plan.retained)}")
    print(f"still running: {len(plan.running)}")
    for row in plan.selected[:PREVIEW_LIMIT]:
        print(f"  - {row.name}  [{row.state}]  {row.image}")
    if len(plan.selected) > PREVIEW_LIMIT:
        print(f"  ... and {len(plan.selected) - PREVIEW_LIMIT} more")
    for row in plan.running[:PREVIEW_LIMIT]:
        if all(row is not item for item in plan.selected):
            print(f"  keep running: {row.name}")


def apply_plan(plan: ReclaimPlan) -> int:
    removed = 0
    failures: list[tuple[str, str]] = []
    for row in plan.selected:
        if row.state in {"running", "created", "paused", "restarting"}:
            stopped = _docker(["stop", "--time=10", row.container_id])
            if stopped.returncode != 0:
                failures.append((row.name, f"stop exit={stopped.returncode}"))
                continue
        deleted = _docker(["rm", row.container_id])
        if deleted.returncode != 0:
            failures.append((row.name, f"rm exit={deleted.returncode}"))
            continue
        removed += 1
    print(f"removed: {removed}")
    if failures:
        print(f"failed: {len(failures)}")
        for name, reason in failures[:PREVIEW_LIMIT]:
            print(f"  ! {name}: {reason}")
        return 1
    return 0


def apply_images(rows: tuple[ImageRow, ...]) -> int:
    failures: list[tuple[str, str]] = []
    for row in rows:
        deleted = _docker(["image", "rm", row.reference])
        if deleted.returncode != 0:
            failures.append((row.reference, f"rm exit={deleted.returncode}"))
    print(f"images removed: {len(rows) - len(failures)}")
    for reference, reason in failures[:PREVIEW_LIMIT]:
        print(f"  ! {reference}: {reason}")
    return 1 if failures else 0


def apply_volumes(names: tuple[str, ...]) -> int:
    failures: list[tuple[str, str]] = []
    for name in names:
        deleted = _docker(["volume", "rm", name])
        if deleted.returncode != 0:
            failures.append((name[:12] + "…", f"rm exit={deleted.returncode}"))
    print(f"volumes removed: {len(names) - len(failures)}")
    for label, reason in failures[:PREVIEW_LIMIT]:
        print(f"  ! {label}: {reason}")
    return 1 if failures else 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="回收本项目遗留的 Docker 容器")
    parser.add_argument("--apply", action="store_true", help="真正删除；缺省只预览")
    parser.add_argument("--keep", type=int, default=0, help="保留最新 N 个已退出容器")
    parser.add_argument(
        "--include-running",
        action="store_true",
        help="连运行中的自有容器也停掉并删除（先 stop 再 rm）",
    )
    parser.add_argument(
        "--images",
        action="store_true",
        help="额外删除被 vN 取代的 cda-eda:unified-frozen-fifo-v* 旧标签",
    )
    parser.add_argument(
        "--volumes",
        action="store_true",
        help="额外删除未被使用的匿名卷（具名卷永不入选）",
    )
    args = parser.parse_args(argv)
    if args.keep < 0:
        parser.error("--keep 不能为负数")
    try:
        rows = load_rows()
    except (RuntimeError, FileNotFoundError, subprocess.TimeoutExpired) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    plan = select_reclaimable(rows, include_running=args.include_running, keep=args.keep)
    _print_plan(plan, apply=args.apply)
    stale_images: tuple[ImageRow, ...] = ()
    orphan_volumes: tuple[str, ...] = ()
    try:
        if args.images:
            stale_images = select_superseded_frozen_images(load_images())
            print(f"superseded images: {len(stale_images)}")
            for row in stale_images[:PREVIEW_LIMIT]:
                print(f"  - {row.reference}")
        if args.volumes:
            orphan_volumes = load_orphan_anonymous_volumes()
            print(f"orphan anonymous volumes: {len(orphan_volumes)}")
    except (RuntimeError, FileNotFoundError, subprocess.TimeoutExpired) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if not args.apply:
        print("dry-run: 未删除任何资源；确认后加 --apply")
        return 0
    status = apply_plan(plan)
    if args.images:
        status |= apply_images(stale_images)
    if args.volumes:
        status |= apply_volumes(orphan_volumes)
    return status


if __name__ == "__main__":
    raise SystemExit(main())