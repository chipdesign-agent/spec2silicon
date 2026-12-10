"""形式报告与工具可用性分离，形式结论永不作为仿真结论。"""
from __future__ import annotations

import re
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.artifacts import ArtifactRef
from app.models.enums import ToolStatus
from app.models.workflow_contracts import Sha256
from app.verification.packages.formal import RegisteredFormalTask, registered_formal_tasks


class FormalReport(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal[1, 2] = 1
    task_manifest: RegisteredFormalTask | None = None
    verification_digest: Sha256 | None = None
    specification_digest: Sha256 | None = None
    manifest_artifact: ArtifactRef | None = None
    cover_hits: tuple[str, ...] = ()
    signoff: Literal[False] = False
    bundle_digest: str | None = None
    verification_package: str = "legacy"
    parameters: dict[str, int] | None = None
    tasks: tuple[str, ...]
    mode: Literal["bmc", "prove", "cover"]
    status: Literal["PASS", "FAIL", "UNKNOWN", "ERROR"] | None = None
    tool_status: ToolStatus
    engine: str = "smtbmc z3"
    depth: int = Field(gt=0)
    isolation: Literal["none", "docker"]
    workspace: str
    reason: str = ""
    status_artifact: ArtifactRef | None = None
    log_artifact: ArtifactRef | None = None
    archive_artifact: ArtifactRef | None = None
    environment_artifact: ArtifactRef | None = None
    execution_artifact: ArtifactRef | None = None
    input_artifacts: tuple[ArtifactRef, ...] = ()
    engine_log_artifacts: tuple[ArtifactRef, ...] = ()
    trace_artifacts: tuple[ArtifactRef, ...] = ()
    assertion_count: int | None = Field(default=None, ge=0)
    cover_count: int | None = Field(default=None, ge=0)
    assertion_check_artifact: ArtifactRef | None = None
    #: 本次实际参与证明的 RTL 副本；候选输入时 checksum 必须与请求候选一致。
    rtl: ArtifactRef | None = None
    rtl_source: Literal["golden", "candidate"] = "golden"
    #: formal-history.zip 的实际收录量；超过上限时只截断归档，不改形式结论。
    archive_files: int = Field(default=0, ge=0)
    archive_bytes: int = Field(default=0, ge=0)
    archive_complete: bool = True
    simulation_pass: Literal[False] = False

    @model_validator(mode="after")
    def enhanced_scope(self) -> Self:
        task = self.task_manifest
        if self.schema_version == 2:
            if (task is None or self.verification_package != "enhanced-v1" or self.bundle_digest is None
                    or self.verification_digest is None or self.specification_digest is None):
                raise ValueError("新版形式报告必须包含完整工程与登记任务范围")
            if re.fullmatch(r"sha256:[0-9a-f]{64}", self.bundle_digest) is None:
                raise ValueError("新版形式报告必须绑定规范工程摘要")
            registered = {item.id: item for item in registered_formal_tasks(task.design, task.parameters)}
            if registered.get(task.id) != task:
                raise ValueError("形式任务不能改变登记模式、深度、假设或属性")
            if (self.tasks, self.mode, self.depth, self.engine, self.parameters) != (
                (task.id,), task.mode, task.depth, task.engine, task.parameters,
            ):
                raise ValueError("形式原生报告配置与任务 manifest 不一致")
            if self.tool_status == ToolStatus.OK:
                if (
                    self.status_artifact is None
                    or not self.engine_log_artifacts
                    or self.assertion_check_artifact is None
                ):
                    raise ValueError("形式结论必须有原生状态、引擎日志和属性库存")
                expected_assertions = sum(item.kind == "assert" for item in task.properties)
                expected_covers = sum(item.kind == "cover" for item in task.properties)
                if (self.assertion_count, self.cover_count) != (expected_assertions, expected_covers):
                    raise ValueError("实际属性库存不能缺少登记属性")
                covers = {item.name for item in task.properties if item.kind == "cover"}
                if len(set(self.cover_hits)) != len(self.cover_hits) or not set(self.cover_hits) <= covers:
                    raise ValueError("cover 命中只能来自登记属性，不能重复或混用任务")
                if self.status == "PASS" and task.mode == "cover" and set(self.cover_hits) != covers:
                    raise ValueError("cover PASS 必须有全部真实命中记录")
        elif task is not None:
            raise ValueError("旧报告不能混入新版任务范围")
        if self.tool_status != ToolStatus.OK and self.status is not None:
            raise ValueError("工具不可用不能生成形式结论")
        return self
