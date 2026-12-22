"""容器配额与回收选择的纯逻辑测试（不启动 Docker、不连数据库）。"""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.errors import ConfigurationError, ConflictError
from app.sandbox.controller import HostSandboxController, ResolvedImage, SandboxCapacityError
from app.sandbox.limits import (
    DEFAULT_MAX_CONTAINERS,
    DEFAULT_REAP_GRACE_S,
    keep_containers,
    resolve_max_containers,
    resolve_reap_grace_s,
)
from app.sandbox.models import ContainerSpec
from app.sandbox.reclaim import (
    ContainerRow,
    ImageRow,
    select_orphan_anonymous_volumes,
    select_reclaimable,
    select_superseded_frozen_images,
)

JOB_ID = "0123456789abcdef0123456789abcdef"
IMAGE_ID = "sha256:" + "0" * 64
SPEC = ContainerSpec(
    job_id=JOB_ID,
    attempt=1,
    fencing_token=3,
    tenant="acme",
    project="p1",
    workspace="w1",
    subject="user:alice",
    owner="user:alice",
    image=IMAGE_ID,
    argv=("true",),
    cpus=1,
    memory_mib=512,
)
RESOLVED = ResolvedImage(reference=IMAGE_ID, image_id=IMAGE_ID, digests=())


# --------------------------------------------------------------------------- 配额


def test_default_cap_is_three_and_env_can_raise_it() -> None:
    assert DEFAULT_MAX_CONTAINERS == 3
    assert resolve_max_containers({}) == 3
    assert resolve_max_containers({"CDA_SANDBOX_MAX_CONTAINERS": "5"}) == 5
    assert DEFAULT_REAP_GRACE_S == 60.0
    assert resolve_reap_grace_s({"CDA_SANDBOX_REAP_GRACE_S": "0"}) == 0.0


@pytest.mark.parametrize("value", ["0", "-1", "33", "abc", "3.5"])
def test_invalid_cap_fails_closed(value: str) -> None:
    with pytest.raises(ConfigurationError):
        resolve_max_containers({"CDA_SANDBOX_MAX_CONTAINERS": value})


@pytest.mark.parametrize("value", ["-1", "nan", "3601", "soon"])
def test_invalid_grace_fails_closed(value: str) -> None:
    with pytest.raises(ConfigurationError):
        resolve_reap_grace_s({"CDA_SANDBOX_REAP_GRACE_S": value})


def test_keep_containers_is_opt_in() -> None:
    assert keep_containers({}) is False
    assert keep_containers({"CDA_SANDBOX_KEEP_CONTAINERS": "0"}) is False
    assert keep_containers({"CDA_SANDBOX_KEEP_CONTAINERS": "1"}) is True


# --------------------------------------------------------------------------- 回收选择


def _row(name: str, *, state: str = "exited", managed: bool = False, image: str = "cda-eda:6.9",
         created_at: str = "") -> ContainerRow:
    return ContainerRow(
        container_id=name[:12],
        name=name,
        image=image,
        state=state,
        managed=managed,
        created_at=created_at,
    )


def test_ownership_requires_explicit_evidence() -> None:
    plan = select_reclaimable([
        _row("cda-0123456789ab-a1-f1", managed=True),
        _row("cda-unified-it-aa"),
        _row("cda-task-mysql-aa", image="mysql:8.4"),
        _row("wizardly_hopper", image="cda-app:1.0"),
        _row("someones-db", image="postgres:16"),
        _row("cda-storage-mysql", image="mysql:8.4"),
        _row("cda-app-v3", image="cda-app:1.0"),
    ])
    selected = {row.name for row in plan.selected}
    assert "cda-0123456789ab-a1-f1" in selected
    assert "cda-unified-it-aa" in selected
    assert "cda-task-mysql-aa" in selected
    assert "wizardly_hopper" in selected
    assert "someones-db" not in selected
    assert "cda-storage-mysql" not in selected
    assert "cda-app-v3" not in selected
    assert plan.foreign == 3


def test_keep_retains_only_the_newest_exited() -> None:
    rows = [
        _row("cda-unified-it-old", created_at="2026-11-20 10:00:00 +0000 UTC"),
        _row("cda-unified-it-new", created_at="2026-11-22 10:00:00 +0000 UTC"),
        _row("cda-unified-it-mid", created_at="2026-11-21 10:00:00 +0000 UTC"),
    ]
    plan = select_reclaimable(rows, keep=1)
    assert [row.name for row in plan.retained] == ["cda-unified-it-new"]
    assert {row.name for row in plan.selected} == {
        "cda-unified-it-old",
        "cda-unified-it-mid",
    }


def test_running_containers_need_explicit_opt_in() -> None:
    rows = [
        _row("cda-0123456789ab-a1-f1", state="running", managed=True),
        _row("cda-unified-it-aa", state="exited"),
    ]
    plan = select_reclaimable(rows)
    assert [row.name for row in plan.selected] == ["cda-unified-it-aa"]
    assert [row.name for row in plan.running] == ["cda-0123456789ab-a1-f1"]
    plan_all = select_reclaimable(rows, include_running=True)
    assert {row.name for row in plan_all.selected} == {
        "cda-0123456789ab-a1-f1",
        "cda-unified-it-aa",
    }


def test_negative_keep_is_rejected() -> None:
    with pytest.raises(ValueError):
        select_reclaimable([_row("cda-unified-it-aa")], keep=-1)


def test_superseded_frozen_images_keep_only_newest_version() -> None:
    rows = [
        ImageRow(image_id="a", repository="cda-eda", tag="unified-frozen-fifo-v6"),
        ImageRow(image_id="b", repository="cda-eda", tag="unified-frozen-fifo-v1"),
        ImageRow(image_id="c", repository="cda-eda", tag="unified-frozen-fifo-v5"),
        ImageRow(image_id="d", repository="cda-eda", tag="6.9"),
        ImageRow(image_id="e", repository="cda-eda", tag="unified-scratch-yaml603"),
        ImageRow(image_id="f", repository="mysql", tag="8.4"),
    ]
    stale = select_superseded_frozen_images(rows)
    assert {row.tag for row in stale} == {"unified-frozen-fifo-v1", "unified-frozen-fifo-v5"}
    assert select_superseded_frozen_images([
        ImageRow(image_id="a", repository="cda-eda", tag="unified-frozen-fifo-v6")
    ]) == ()


def test_only_unused_anonymous_volumes_are_selected() -> None:
    anonymous = "a" * 64
    used = "b" * 64
    named = "cda-storage-mysql-data"
    assert select_orphan_anonymous_volumes(
        [anonymous, used, named], in_use=frozenset({used})
    ) == (anonymous,)
    assert select_orphan_anonymous_volumes(
        [anonymous, used, named], in_use=frozenset({anonymous, used})
    ) == ()


# --------------------------------------------------------------------------- 控制器门禁


class _StubDocker:
    """按命令 key 返回预置输出；容器表就是唯一事实来源。"""

    def __init__(self, containers: dict[str, dict[str, object]]) -> None:
        self.containers = containers
        self.calls: list[str] = []
        self._next_id = 0

    def run(self, key: str, **_: object) -> SimpleNamespace:
        self.calls.append(key)
        if key == "docker.ps_managed":
            return SimpleNamespace(exit_code=0, stdout="\n".join(self.containers), stderr="")
        if key == "docker.inspect":
            target = str(_.get("positionals", ("",))[0])
            payload = self.containers[target]
            return SimpleNamespace(exit_code=0, stdout=json.dumps([payload]), stderr="")
        if key == "docker.rm":
            self.containers.pop(str(_.get("positionals", ("",))[0]), None)
            return SimpleNamespace(exit_code=0, stdout="", stderr="")
        if key == "docker.create":
            self._next_id += 1
            container_id = f"{self._next_id:064x}"
            name = "cda-0123456789ab-a1-f3"
            self.containers[container_id] = _payload(container_id, name, "created")
            return SimpleNamespace(exit_code=0, stdout=container_id + "\n", stderr="")
        return SimpleNamespace(exit_code=1, stdout="", stderr="unexpected")


def _payload(container_id: str, name: str, status: str, *, finished: str = "") -> dict[str, object]:
    return {
        "Id": container_id,
        "Name": f"/{name}",
        "Image": IMAGE_ID,
        "State": {"Status": status, "ExitCode": 0, "FinishedAt": finished},
        "Config": {"Labels": {"cda.managed": "1"}},
        "HostConfig": {},
    }


def _ago(seconds: float) -> str:
    return (datetime.now(UTC) - timedelta(seconds=seconds)).isoformat().replace("+00:00", "Z")


def _controller(executor: _StubDocker, *, limit: int = 3, grace: float = 60.0) -> HostSandboxController:
    return HostSandboxController(executor, max_containers=limit, reap_grace_s=grace)  # type: ignore[arg-type]


@pytest.mark.skipif(os.name == "nt", reason="受管容器控制器只接受 Linux/WSL 的 docker socket")
def test_create_reclaims_stale_exited_containers_first() -> None:
    executor = _StubDocker({
        "a" * 64: _payload("a" * 64, "cda-aaaaaaaaaaaa-a1-f1", "exited", finished=_ago(600)),
        "b" * 64: _payload("b" * 64, "cda-bbbbbbbbbbbb-a1-f1", "exited", finished=_ago(600)),
    })
    controller = _controller(executor)

    ref = controller.create(SPEC, image=RESOLVED)

    assert ref.container_id
    assert "docker.rm" in executor.calls
    assert executor.calls[-1] == "docker.create"


@pytest.mark.skipif(os.name == "nt", reason="受管容器控制器只接受 Linux/WSL 的 docker socket")
def test_create_refuses_at_capacity() -> None:
    executor = _StubDocker({
        "a" * 64: _payload("a" * 64, "cda-aaaaaaaaaaaa-a1-f1", "running"),
        "b" * 64: _payload("b" * 64, "cda-bbbbbbbbbbbb-a1-f1", "running"),
        "c" * 64: _payload("c" * 64, "cda-cccccccccccc-a1-f1", "created"),
    })
    controller = _controller(executor)

    with pytest.raises(SandboxCapacityError) as raised:
        controller.create(SPEC, image=RESOLVED)

    assert raised.value.context["limit"] == 3
    assert "docker.create" not in executor.calls
    assert "docker.rm" not in executor.calls


@pytest.mark.skipif(os.name == "nt", reason="受管容器控制器只接受 Linux/WSL 的 docker socket")
def test_recent_exit_is_kept_within_grace_window() -> None:
    executor = _StubDocker({
        "a" * 64: _payload("a" * 64, "cda-aaaaaaaaaaaa-a1-f1", "exited", finished=_ago(5)),
        "b" * 64: _payload("b" * 64, "cda-bbbbbbbbbbbb-a1-f1", "running"),
        "c" * 64: _payload("c" * 64, "cda-cccccccccccc-a1-f1", "running"),
    })
    controller = _controller(executor)

    with pytest.raises(ConflictError):
        controller.create(SPEC, image=RESOLVED)
    assert "docker.rm" not in executor.calls


@pytest.mark.skipif(os.name == "nt", reason="受管容器控制器只接受 Linux/WSL 的 docker socket")
def test_controller_reclaim_keeps_requested_newest() -> None:
    executor = _StubDocker({
        "a" * 64: _payload("a" * 64, "cda-aaaaaaaaaaaa-a1-f1", "exited", finished=_ago(900)),
        "b" * 64: _payload("b" * 64, "cda-bbbbbbbbbbbb-a1-f1", "exited", finished=_ago(60)),
    })
    controller = _controller(executor)

    report = controller.reclaim(keep=1)

    assert report.removed == ("cda-aaaaaaaaaaaa-a1-f1",)
    assert report.retained == ("cda-bbbbbbbbbbbb-a1-f1",)
    assert list(executor.containers) == ["b" * 64]
