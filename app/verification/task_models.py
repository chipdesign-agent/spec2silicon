"""Verification Task / Plan 领域契约。

Task 是长期业务上下文，不保存 PASS/FAIL；Plan 是不可变的受管运行配置，
真实结论只来自固定 Revision、Plan 和 Workflow 的统一 Run 证据。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Annotated

from pydantic import Field, StrictBool, StrictInt
from pydantic.json_schema import SkipJsonSchema

from app.models.rtl_bundle import text_bundle_digest
from app.scheduling.models import ResourceRequest
from app.security.scope import ResourceScope
from app.workflow.unified.models import Checksum, Contract, Name, StableId, VerilogName

TASK_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$")


class VerificationTaskStatus(StrEnum):
    OPEN = "open"
    ARCHIVED = "archived"


class VerificationPlanBody(Contract):
    """Plan 只固定运行批准所需的配置，不复制 Revision 的 RTL 或验证包。"""

    profile: Name
    profile_version: StrictInt = Field(ge=1, le=2**31 - 1)
    resources: ResourceRequest
    top_module: VerilogName | None = None
    accept_clamp: StrictBool = False
    #: 服务端派生来源标记（如 ``reverify:<operation>``）；用户 Plan 不带。
    #: 批准配置相同但派生来源不同的版本必须各自成版：旁表一个版本只冻结一份
    #: 完整输入，来源标记让「同配置、不同基准 Revision」的派生合法拿到新版本号。
    #: 不进公开 JSON Schema：旧 OpenAPI 契约摘要冻结（legacy_hashes_immutable）。
    derived_from: Annotated[str | None, SkipJsonSchema()] = Field(
        default=None, min_length=1, max_length=128
    )

    def payload(self) -> dict[str, object]:
        data = self.model_dump(mode="json")
        # 缺省不进正文：历史版本落库时没有这个键，checksum 必须原样可读。
        if self.derived_from is None:
            data.pop("derived_from")
        return data

    @property
    def checksum(self) -> Checksum:
        return text_bundle_digest(self.payload())


@dataclass(frozen=True)
class VerificationTaskRecord:
    task_id: str
    scope: ResourceScope
    design_id: str
    task_key: str
    name: str
    description: str
    status: VerificationTaskStatus
    version: int
    checksum: str
    created_by: str
    created_at: datetime
    updated_by: str
    updated_at: datetime

    def payload(self) -> dict[str, object]:
        return {
            "task_key": self.task_key,
            "name": self.name,
            "description": self.description,
            "status": self.status.value,
        }

    @property
    def expected_checksum(self) -> Checksum:
        return text_bundle_digest(self.payload())


@dataclass(frozen=True)
class VerificationPlanVersionRecord:
    plan_version_id: str
    task_id: str
    scope: ResourceScope
    design_id: str
    version: int
    body: VerificationPlanBody
    checksum: str
    message: str
    created_by: str
    created_at: datetime

    def __post_init__(self) -> None:
        if self.checksum != self.body.checksum:
            raise ValueError("Verification Plan 正文与 checksum 不一致")


class VerificationContext(Contract):
    """Run 固定引用的 Task/Plan 身份；写入前必须在同一事务内重新锁定校验。"""

    task_id: StableId
    plan_version_id: StableId
    plan_version: StrictInt = Field(ge=1, le=2**31 - 1)
    plan_checksum: Checksum


@dataclass(frozen=True)
class VerificationTaskSummary:
    task: VerificationTaskRecord
    latest_plan_version_id: str | None = None
    latest_plan_version: int | None = None
    run_count: int = 0
    latest_run_id: str | None = None
    latest_run_state: str | None = None


__all__ = [
    "TASK_KEY_RE",
    "VerificationContext",
    "VerificationPlanBody",
    "VerificationPlanVersionRecord",
    "VerificationTaskRecord",
    "VerificationTaskStatus",
    "VerificationTaskSummary",
]
