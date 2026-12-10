"""Simulator Profile IDE 路由：批准目录边界、幂等回执、启停/元数据分路、版本不可编辑。

配置解析与 catalogue 对账在 ``tests/unit/test_verification_profile_service.py`` 里盯；
这里只盯控制器不许越过的线（方案 §5.2 / §5.4）：

* 仿真器名只能来自服务端批准目录，客户端传不进任意可执行文件；
* ``availability`` 每请求现算，不复用写库时那份结论（红线 1/9）；
* ``POST`` 用 ``Idempotency-Key`` 兜住 uuid 主键：重放读回原回执，绝不二次落库；
* 改状态与改元数据互斥，归档走 ``archive`` 而不是「重新启用」的近路。
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from typing import Any
from unittest.mock import Mock

from fastapi import FastAPI

from app.api.v3.ide_profiles import register_ide_profile_routes
from app.errors import ConflictError, InvalidRequestError, ResourceNotFoundError
from app.persistence.ide_operations import MAX_RECEIPT_BYTES
from app.security.authorization import Action, AuditOutcome
from app.security.scope import Role
from app.verification.profile_models import (
    ProfileStatus,
    SimulatorProfileRecord,
    VersionStatus,
    profile_head_digest,
)
from app.verification.profile_service import SimulatorProfileService
from tests.support.ide_api import BASE, CURSOR_KEY, ide_client, workspace_scope

# 复用领域单测里已经验证过的 spec/version/report 正文，避免两处各写一份。
from tests.unit.test_verification_preflight import _report, _spec, _version  # noqa: PLC2701

PROFILE_ID = "1" * 32
OTHER_PROFILE = "3" * 32
NOW = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
PROFILES = f"{BASE}/simulator-profiles"
PROFILE = f"{PROFILES}/{PROFILE_ID}"
VERSIONS = f"{PROFILE}/versions"
STALE = '"ide-v1-' + "0" * 64 + '"'
ETAG = re.compile(r'^"ide-v1-[0-9a-f]{64}"$')


def _head(
    *,
    status: ProfileStatus = ProfileStatus.ACTIVE,
    default_version: int = 1,
    head_version: int = 1,
    version: int = 1,
    profile_id: str = PROFILE_ID,
    display_name: str = "Sim Default",
) -> SimulatorProfileRecord:
    checksum = profile_head_digest(
        name="sim-default", display_name=display_name, description="",
        status=status, default_version=default_version, head_version=head_version,
    )
    return SimulatorProfileRecord(
        profile_id=profile_id, scope=workspace_scope(), name="sim-default",
        display_name=display_name, description="", status=status,
        default_version=default_version, head_version=head_version, version=version,
        checksum=checksum, created_by="user:ide", created_at=NOW,
        updated_by="user:ide", updated_at=NOW,
    )


def _spec_payload() -> dict[str, Any]:
    return _spec().model_dump(mode="json", by_alias=True)


def _create_body(**overrides: object) -> dict[str, Any]:
    body: dict[str, Any] = {
        "schema": 1, "name": "sim-default", "display_name": "Sim Default",
        "description": "", "message": "first", "spec": _spec_payload(),
    }
    body.update(overrides)
    return body


class FakeOperations:
    """镜像真实 :class:`IdeOperationStore` 的回执规则：键相同才回放，换正文 409。

    真实 SQL（唯一键冲突、摘要复核、16KiB 上限）在 MySQL 集成测试里盯；
    这里必须让路由拿到与生产一致的语义，否则单测会放过「回执读不回来」这类缺陷。
    """

    def __init__(self) -> None:
        self.rows: dict[tuple[str, ...], tuple[str, dict[str, Any]]] = {}
        self.inserts: list[dict[str, Any]] = []

    def read(self, operation: Any) -> dict[str, Any] | None:
        found = self.rows.get(operation.lookup_values())
        if found is None:
            return None
        if found[0] != operation.request_checksum:
            raise ConflictError("幂等键已用于不同请求")
        return found[1]

    def insert_once(self, operation: Any, result: dict[str, Any], now: datetime) -> bool:
        raw = json.dumps(result, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                         allow_nan=False)
        if len(raw.encode("utf-8")) > MAX_RECEIPT_BYTES:
            raise InvalidRequestError("操作回执只能保存有界身份与版本摘要")
        self.inserts.append(result)
        key = operation.lookup_values()
        if key in self.rows:
            return False
        self.rows[key] = (operation.request_checksum, result)
        return True


def build(
    *, cursor_key: bytes | None = CURSOR_KEY,
) -> tuple[FastAPI, Mock, FakeOperations]:
    app = FastAPI()
    profiles = Mock(spec=SimulatorProfileService)
    # 详情投影默认有可用版本；单测想验「没有默认」时分_case 覆写。
    profiles.default_version.return_value = _version()
    profiles.validate.return_value = _report("ready")
    operations = FakeOperations()
    register_ide_profile_routes(app, profiles=profiles, operations=operations,
                                cursor_key=cursor_key)
    return app, profiles, operations


def _created_response(profiles: Mock) -> tuple[Any, Any]:
    record, version = _head(), _version()
    profiles.create.return_value = (record, version, _report("ready"))
    return record, version


# ------------------------------------------------------------------ 列表分页


def test_list_projects_heads_and_signs_keyset_cursor() -> None:
    app, profiles, _ = build()
    profiles.search.return_value = (_head(), _head(profile_id=OTHER_PROFILE), _head())
    with ide_client(app) as (client, _):
        got = client.get(f"{PROFILES}?limit=2")
        assert got.status_code == 200, got.text
        body = got.json()
        assert body["has_more"] is True and len(body["items"]) == 2
        assert body["items"][0]["profile_id"] == PROFILE_ID
        assert "spec" not in json.dumps(body["items"][0]), "列表不搬版本正文"
        # 只取 limit 条：多探的那条不能混进 items。
        assert profiles.search.call_args.kwargs["limit"] == 3
        cursor = body["next_cursor"]
        assert client.get(f"{PROFILES}?limit=2&cursor={cursor}").status_code == 200
        # 游标绑 filters：换个 status 继续翻必须重来。
        hijacked = client.get(f"{PROFILES}?limit=2&status=active&cursor={cursor}")
        assert hijacked.status_code == 422, hijacked.text


def test_list_without_cursor_key_is_configuration_error() -> None:
    app, profiles, _ = build(cursor_key=None)
    profiles.search.return_value = ()
    with ide_client(app) as (client, _):
        got = client.get(PROFILES)
        assert got.status_code == 500, got.text
        assert got.json()["code"] == "CONFIGURATION_ERROR"
        profiles.search.assert_not_called()


# ---------------------------------------------------------------- 批准目录


def test_catalogue_marks_unprobed_commercial_recipes_unknown() -> None:
    """商业配方本轮没有 Provider：只能说 unknown，不能说没装也不能说就绪。"""

    app = FastAPI()
    # catalogue 不碰存储，用真实服务跑一遍，保证「unknown」来自真实判定而不是 Mock 台词。
    service = SimulatorProfileService(Mock(), readiness=lambda: ["verilator"])
    register_ide_profile_routes(app, profiles=service, operations=FakeOperations(),
                                cursor_key=CURSOR_KEY)
    with ide_client(app) as (client, _):
        body = client.get(f"{BASE}/simulator-catalogue").json()
        entries = {item["catalogue_profile_id"]: item for item in body["items"]}
        assert entries["verilator"]["availability"] == "ready"
        assert entries["icarus"]["availability"] == "not_ready"
        commercial = [item for item in body["items"] if not item["local_runnable"]]
        assert commercial, "批准目录里应当有商业配方"
        assert all(item["availability"] == "unknown" for item in commercial)
        assert all(item["experimental"] for item in commercial)


def test_catalogue_respects_experimental_switch() -> None:
    app, profiles, _ = build()
    profiles.catalogue.return_value = ()
    with ide_client(app) as (client, _):
        assert client.get(f"{BASE}/simulator-catalogue?include_experimental=false").status_code == 200
        assert profiles.catalogue.call_args.kwargs["include_experimental"] is False


# ------------------------------------------------------------------ 不落库校验


def test_preview_validates_without_writing_anything() -> None:
    app, profiles, operations = build()
    profiles.preview.return_value = _report("unknown")
    with ide_client(app, role=Role.VIEWER) as (client, directory):
        got = client.post(f"{PROFILES}/preview", json={"schema": 1, "spec": _spec_payload()})
        assert got.status_code == 200, got.text
        assert got.json()["availability"] == "unknown"
        assert got.json()["simulator"] == "verilator"
        profiles.create.assert_not_called()
        assert operations.inserts == []
        # 读身份即可：向导页实时提示不该要求写权限，也不留审计。
        assert directory.actions() == []


def test_preview_rejects_recipe_outside_catalogue() -> None:
    app, profiles, _ = build()
    profiles.preview.side_effect = InvalidRequestError("Simulator Profile 配置不合法")
    with ide_client(app) as (client, _):
        got = client.post(f"{PROFILES}/preview", json={"schema": 1, "spec": _spec_payload()})
        assert got.status_code == 422, got.text
        assert got.json()["code"] == "INVALID_REQUEST"


# ---------------------------------------------------------------- 新建与幂等


def test_create_requires_idempotency_key() -> None:
    app, profiles, _ = build()
    with ide_client(app) as (client, _):
        got = client.post(PROFILES, json=_create_body())
        assert got.status_code == 422, got.text
        profiles.create.assert_not_called()


def test_create_forbidden_for_viewer() -> None:
    app, profiles, _ = build()
    with ide_client(app, role=Role.VIEWER) as (client, directory):
        got = client.post(PROFILES, json=_create_body(), headers={"Idempotency-Key": "k-1"})
        assert got.status_code == 403, got.text
        profiles.create.assert_not_called()
        assert directory.actions()[-1] is Action.MANAGE_SIMULATOR_PROFILES
        assert directory.events[-1].outcome is AuditOutcome.DENIED


def test_create_returns_receipt_that_round_trips_and_stays_bounded() -> None:
    app, profiles, operations = build()
    _created_response(profiles)
    with ide_client(app) as (client, _):
        got = client.post(PROFILES, json=_create_body(), headers={"Idempotency-Key": "k-1"})
        assert got.status_code == 201, got.text
        body = got.json()
        assert body["created"] is True
        assert body["profile"]["profile_id"] == PROFILE_ID
        assert body["version"]["simulator"] == "verilator"
        assert ETAG.match(got.headers["etag"]), got.headers.get("etag")
        raw = json.dumps(operations.inserts[0], ensure_ascii=False, separators=(",", ":"))
        assert len(raw.encode("utf-8")) <= MAX_RECEIPT_BYTES, "回执超限会在重放时 422"
        # 回执必须是别名形态：域模型 Contract 不接受字段名，否则重放读回来就 500。
        assert "schema" in raw and '"schema_version"' not in raw


def test_create_replay_reads_original_receipt_without_second_row() -> None:
    app, profiles, operations = build()
    _created_response(profiles)
    with ide_client(app) as (client, _):
        first = client.post(PROFILES, json=_create_body(), headers={"Idempotency-Key": "k-1"})
        assert first.status_code == 201, first.text
        assert profiles.create.call_count == 1
        replay = client.post(PROFILES, json=_create_body(), headers={"Idempotency-Key": "k-1"})
        assert replay.status_code == 200, replay.text
        assert profiles.create.call_count == 1, "重放绝不能二次落库"
        assert replay.json()["created"] is False
        assert replay.json()["profile"]["profile_id"] == PROFILE_ID
        assert len(operations.inserts) == 1


def test_create_key_reused_for_different_request_is_conflict() -> None:
    app, profiles, _ = build()
    profiles.create.side_effect = lambda **kwargs: (_head(), _version(), _report("ready"))
    with ide_client(app) as (client, _):
        assert client.post(PROFILES, json=_create_body(),
                           headers={"Idempotency-Key": "k-1"}).status_code == 201
        other = client.post(PROFILES, json=_create_body(display_name="另一个"),
                            headers={"Idempotency-Key": "k-1"})
        assert other.status_code == 409, other.text
        assert profiles.create.call_count == 1


def test_create_receipt_race_returns_the_winner() -> None:
    """并发失败方不把自己刚建的那行当结果，而是读回先到者的回执。"""

    app, profiles, operations = build()
    _created_response(profiles)
    with ide_client(app) as (client, _):
        assert client.post(PROFILES, json=_create_body(),
                           headers={"Idempotency-Key": "k-1"}).status_code == 201
    # 拿一份真实回执当「先到者」，只把身份改成另一个 profile，
    # 这样才能证明失败方返回的不是自己本次新建的那行。
    winner = dict(next(iter(operations.rows.values()))[1])
    winner["profile"] = {**winner["profile"], "profile_id": OTHER_PROFILE}

    class LosingRace(FakeOperations):
        def __init__(self, receipt: dict[str, Any]) -> None:
            super().__init__()
            self.receipt = receipt

        def insert_once(self, operation: Any, result: dict[str, Any], now: datetime) -> bool:
            self.rows[operation.lookup_values()] = (operation.request_checksum, self.receipt)
            return False

    raced = FastAPI()
    register_ide_profile_routes(raced, profiles=profiles, operations=LosingRace(winner),
                                cursor_key=CURSOR_KEY)
    with ide_client(raced) as (client, _):
        got = client.post(PROFILES, json=_create_body(), headers={"Idempotency-Key": "k-1"})
        assert got.status_code == 200, got.text
        assert got.json()["created"] is False
        assert got.json()["profile"]["profile_id"] == OTHER_PROFILE, "只能认先到者"


# -------------------------------------------------------------------- 详情


def test_detail_reports_current_probe_not_the_cached_verdict() -> None:
    app, profiles, _ = build()
    profiles.require.return_value = _head()
    profiles.validate.return_value = _report("not_ready")
    with ide_client(app) as (client, _):
        got = client.get(PROFILE)
        assert got.status_code == 200, got.text
        body = got.json()
        assert body["availability"] == "not_ready", "可用性必须来自本次探测"
        assert profiles.validate.call_args.kwargs["version"] == 1
        assert body["default_version_view"]["profile_version_id"] == "f" * 32
        assert body["validation"]["local_runnable"] is True
        assert ETAG.match(got.headers["etag"])


def test_detail_without_default_version_refuses_to_invent_a_verdict() -> None:
    app, profiles, _ = build()
    profiles.require.return_value = _head(default_version=0)
    profiles.default_version.return_value = None
    with ide_client(app) as (client, _):
        body = client.get(PROFILE).json()
        assert body["availability"] == "unknown"
        assert body["validation"] is None
        assert body["default_version_view"] is None
        profiles.validate.assert_not_called()


def test_detail_of_missing_profile_is_404() -> None:
    app, profiles, _ = build()
    profiles.require.side_effect = ResourceNotFoundError("Profile 不存在")
    with ide_client(app) as (client, _):
        assert client.get(PROFILE).status_code == 404


# -------------------------------------------------------------------- PATCH


def test_patch_refuses_mixing_status_with_metadata() -> None:
    app, profiles, _ = build()
    profiles.require.return_value = _head()
    with ide_client(app) as (client, _):
        tag = client.get(PROFILE).headers["etag"]
        mixed = client.patch(PROFILE, json={"schema": 1, "status": "archived",
                                           "display_name": "顺手改个名"},
                             headers={"If-Match": tag})
        assert mixed.status_code == 422, mixed.text
        profiles.archive.assert_not_called()
        profiles.update_meta.assert_not_called()


def test_patch_archive_uses_archive_path_not_reenable() -> None:
    app, profiles, _ = build()
    profiles.require.return_value = _head()
    profiles.archive.return_value = _head(status=ProfileStatus.ARCHIVED, version=2)
    with ide_client(app) as (client, _):
        tag = client.get(PROFILE).headers["etag"]
        got = client.patch(PROFILE, json={"schema": 1, "status": "archived"},
                           headers={"If-Match": tag})
        assert got.status_code == 200, got.text
        assert profiles.archive.call_args.kwargs["expected_version"] == 1
        assert got.json()["status"] == "archived"
        profiles.set_enabled.assert_not_called()


def test_patch_disable_and_metadata_take_separate_paths() -> None:
    app, profiles, _ = build()
    profiles.require.return_value = _head()
    profiles.set_enabled.return_value = _head(status=ProfileStatus.DISABLED, version=2)
    profiles.update_meta.return_value = _head(version=2, display_name="Sim Renamed")
    with ide_client(app) as (client, _):
        tag = client.get(PROFILE).headers["etag"]
        disabled = client.patch(PROFILE, json={"schema": 1, "status": "disabled"},
                                headers={"If-Match": tag})
        assert disabled.status_code == 200, disabled.text
        assert profiles.set_enabled.call_args.kwargs["enabled"] is False
        assert disabled.json()["status"] == "disabled"
        profiles.update_meta.assert_not_called()

        renamed = client.patch(PROFILE, json={"schema": 1, "display_name": "改名",
                                             "default_version": 2},
                               headers={"If-Match": tag})
        assert renamed.status_code == 200, renamed.text
        assert profiles.update_meta.call_args.kwargs["default_version"] == 2
        assert profiles.update_meta.call_args.kwargs["expected_version"] == 1
        assert profiles.update_meta.call_args.kwargs["display_name"] == "改名"


def test_patch_requires_if_match_and_rejects_stale_head() -> None:
    app, profiles, _ = build()
    profiles.require.return_value = _head()
    with ide_client(app) as (client, _):
        tag = client.get(PROFILE).headers["etag"]
        assert client.patch(PROFILE, json={"schema": 1, "description": "x"}).status_code == 428
        assert client.patch(PROFILE, json={"schema": 1, "description": "x"},
                            headers={"If-Match": STALE}).status_code == 412
        profiles.update_meta.assert_not_called()
        assert tag != STALE


# -------------------------------------------------------------------- 版本


def test_versions_page_and_cursor_bound_to_profile() -> None:
    app, profiles, _ = build()
    profiles.require.return_value = _head()
    profiles.versions.return_value = (_version(), _version())
    with ide_client(app) as (client, _):
        got = client.get(f"{VERSIONS}?limit=1")
        assert got.status_code == 200, got.text
        body = got.json()
        assert body["has_more"] is True
        cursor = body["next_cursor"]
        other = client.get(f"{PROFILES}/{OTHER_PROFILE}/versions?limit=1&cursor={cursor}")
        # 游标绑了 profile 身份：换集合继续翻必须重来，不能跨集合续翻。
        assert other.status_code == 422, other.text


def test_add_version_replays_as_created_false_and_never_edits_body() -> None:
    app, profiles, _ = build()
    profiles.require.return_value = _head()
    profiles.add_version.return_value = (_version(), True, _report("ready"))
    with ide_client(app) as (client, _):
        tag = client.get(PROFILE).headers["etag"]
        payload = {"schema": 1, "spec": _spec_payload(), "message": "第二个版本"}
        created = client.post(VERSIONS, json=payload, headers={"If-Match": tag})
        assert created.status_code == 201, created.text
        assert created.json()["created"] is True
        # 正文相同靠服务端去重：重放计为 200，不产生新版本行。
        profiles.add_version.return_value = (_version(), False, _report("ready"))
        replay = client.post(VERSIONS, json=payload, headers={"If-Match": tag})
        assert replay.status_code == 200, replay.text
        assert replay.json()["created"] is False
        # 已发布版本的正文不可编辑：版本上唯一允许的写是状态，塞 spec 只能 422。
        edited = client.patch(f"{VERSIONS}/1", json={"schema": 1, "status": "retired",
                                                    "spec": _spec_payload()},
                              headers={"If-Match": tag})
        assert edited.status_code == 422, edited.text
        profiles.set_version_status.assert_not_called()


def test_set_version_status_binds_path_version_and_guards_default() -> None:
    app, profiles, _ = build()
    profiles.require.return_value = _head()
    profiles.set_version_status.return_value = _version(status=VersionStatus.RETIRED)
    with ide_client(app) as (client, _):
        tag = client.get(PROFILE).headers["etag"]
        got = client.patch(f"{VERSIONS}/2", json={"schema": 1, "status": "retired"},
                           headers={"If-Match": tag})
        assert got.status_code == 200, got.text
        assert profiles.set_version_status.call_args.kwargs["version"] == 2
        assert profiles.set_version_status.call_args.kwargs["status"] is VersionStatus.RETIRED
        assert got.json()["status"] == "retired"

        profiles.set_version_status.side_effect = ConflictError("默认版本不能退役")
        blocked = client.patch(f"{VERSIONS}/1", json={"schema": 1, "status": "retired"},
                               headers={"If-Match": tag})
        assert blocked.status_code == 409, blocked.text


def test_validate_replays_current_catalogue_verdict() -> None:
    app, profiles, _ = build()
    profiles.validate.return_value = _report("unknown")
    with ide_client(app) as (client, _):
        got = client.post(f"{PROFILE}/validate?version=2")
        assert got.status_code == 200, got.text
        assert got.json()["availability"] == "unknown"
        assert profiles.validate.call_args.kwargs["version"] == 2
