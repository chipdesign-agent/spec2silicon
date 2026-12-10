"""Run 固定输入的写入与读回（unified_16）。

写入只发生在 Run 创建事务内：与 ``platform_unified_runs`` 同事务、同主键，
要么一起提交要么一起回滚，避免出现「有 Run 没输入」或「有输入没 Run」的半状态。
读回一律复核两件事——正文摘要与登记 ``pin_sha256`` 是否相等、反范式列是否与正文一致；
任一不符都是存储完整性事故（``ArtifactIntegrityError``），不当成用户请求错误。

历史边界：unified_16 之前创建的 Run 没有本表行，``get()`` 返回 ``None`` 而不是补一份猜测的
输入；调用方必须把它显示成「未固定（历史 Run）」，不得回写。
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from app.errors import ArtifactIntegrityError
from app.models.rtl_bundle import text_bundle_digest
from app.persistence.platform_db import PlatformDatabase
from app.security.scope import ResourceScope
from app.workflow.unified.input_pin import RunInputPin

_PIN_COLUMNS = (
    "run_id", "scope_key", "design_id", "revision_id", "snapshot_hash", "source",
    "task_id", "plan_version_id", "plan_version", "plan_checksum",
    "workflow_version_id", "simulator_profile_version_id",
    "provider_digest", "assets_digest", "expected_tests",
    "pin_sha256", "payload_json", "reason_json", "pinned_by", "pinned_at",
)

# 列名写成人可读的字面量（而不是拼接出来）：静态列名校验能直接比对声明形状，
# 集成时不会出现 ``Unknown column``。“声明列 == 本元组”由单测看管。
_INSERT_PIN = (
    "INSERT INTO platform_run_input_pins "
    "(run_id,scope_key,design_id,revision_id,snapshot_hash,source,task_id,plan_version_id,"
    "plan_version,plan_checksum,workflow_version_id,simulator_profile_version_id,"
    "provider_digest,assets_digest,expected_tests,pin_sha256,payload_json,reason_json,"
    "pinned_by,pinned_at) "
    "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"
)


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _naive(value: datetime) -> datetime:
    return value.astimezone(UTC).replace(tzinfo=None) if value.tzinfo else value


class RunInputPinStore:
    def __init__(self, database: PlatformDatabase) -> None:
        self._db = database

    def insert_in_transaction(
        self, conn: Any, *, scope: ResourceScope, run_id: str, pin: RunInputPin,
        actor: str, now: datetime,
    ) -> None:
        """同事务写入冻结正文；调用方保证 Run 行已在本事务内插入。"""

        if pin.design_id == "" or scope.executable is not True:
            raise ArtifactIntegrityError("Run 固定输入必须落在可执行工作区")
        payload = pin.payload()
        self._db.execute(
            conn,
            _INSERT_PIN,
            (
                run_id, scope.scope_key, pin.design_id, pin.revision_id, pin.snapshot_hash,
                pin.source, pin.task_id, pin.plan_version_id, pin.plan_version, pin.plan_checksum,
                pin.workflow_version_id, pin.simulator_profile_version_id,
                pin.provider_digest, pin.assets_digest, pin.expected_tests,
                pin.checksum, _json(payload), _json(list(pin.missing_dimensions())),
                actor, _naive(now),
            ),
        )

    def get(self, *, scope: ResourceScope, run_id: str) -> RunInputPin | None:
        with self._db.connection() as conn:
            row = self._db.fetch_one(
                conn,
                "SELECT * FROM platform_run_input_pins WHERE run_id=%s AND scope_key=%s",
                (run_id, scope.scope_key),
            )
        return None if row is None else self._hydrate(row, scope=scope, run_id=run_id)

    def list_for_plan(
        self, *, scope: ResourceScope, plan_version_id: str, limit: int = 50
    ) -> Sequence[RunInputPin]:
        """某个 Plan 版本被哪些 Run 用过；用于「改草稿不影响已发布计划」的反证。"""

        if not scope.executable or not 1 <= limit <= 100:
            raise ArtifactIntegrityError("Plan 固定输入列表参数无效")
        with self._db.connection() as conn:
            rows = self._db.fetch_all(
                conn,
                "SELECT * FROM platform_run_input_pins "
                "WHERE scope_key=%s AND plan_version_id=%s ORDER BY pinned_at DESC, run_id DESC LIMIT %s",
                (scope.scope_key, plan_version_id, limit),
            )
        return tuple(self._hydrate(row, scope=scope, run_id=str(row["run_id"])) for row in rows)

    def _hydrate(self, row: dict[str, Any], *, scope: ResourceScope, run_id: str) -> RunInputPin:
        try:
            payload = json.loads(str(row["payload_json"]))
        except ValueError as exc:
            raise ArtifactIntegrityError("Run 固定输入不是合法 JSON") from exc
        try:
            pin = RunInputPin.from_payload(payload)
        except ValueError as exc:
            raise ArtifactIntegrityError("Run 固定输入正文无效") from exc
        if str(row["pin_sha256"]) != pin.checksum or text_bundle_digest(payload) != pin.checksum:
            raise ArtifactIntegrityError("Run 固定输入正文与登记摘要不一致", run_id=run_id)
        expected = (
            str(row["run_id"]), str(row["scope_key"]), str(row["design_id"]), str(row["revision_id"]),
            str(row["snapshot_hash"]), str(row["source"]), row["task_id"], row["plan_version_id"],
            row["plan_version"], row["plan_checksum"], row["workflow_version_id"],
            row["simulator_profile_version_id"], str(row["provider_digest"]), row["assets_digest"],
            row["expected_tests"],
        )
        # 第一列是 Run 主键：它不在冻结正文里（正文只描述输入），
        # 所以这里比的是「登记行的归属」而不是正文，仍需与请求的 run_id 相符。
        actual = (
            run_id,
            scope.scope_key, pin.design_id, pin.revision_id, pin.snapshot_hash, pin.source,
            pin.task_id, pin.plan_version_id, pin.plan_version, pin.plan_checksum,
            pin.workflow_version_id, pin.simulator_profile_version_id,
            pin.provider_digest, pin.assets_digest, pin.expected_tests,
        )
        if expected != actual or str(row["scope_key"]) != scope.scope_key:
            raise ArtifactIntegrityError("Run 固定输入列与正文不一致", run_id=run_id)
        try:
            reasons = json.loads(str(row["reason_json"]))
        except ValueError as exc:
            raise ArtifactIntegrityError("Run 固定输入缺项码不是合法 JSON") from exc
        if not isinstance(reasons, list) or tuple(reasons) != pin.missing_dimensions():
            raise ArtifactIntegrityError("Run 固定输入缺项码与正文推导结果不一致", run_id=run_id)
        return pin


__all__ = ["RunInputPinStore"]
