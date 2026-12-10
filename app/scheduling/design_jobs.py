"""企业作业的 revision 输入契约和执行前绑定校验。"""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from app.design.binding import DesignBindingRef, RunBindingService, VerifiedBinding
from app.design.service import RevisionSnapshot
from app.errors import (
    ArtifactError,
    ConflictError,
    DesignBindingInvalidError,
    DesignBindingRequiredError,
    InvalidRequestError,
    ResourceNotFoundError,
    StorageBackendError,
)
from app.models.rtl_bundle import BundleTextInput, SourceText
from app.scheduling.models import JobRecord
from app.scheduling.queue import bound_request_hash
from app.verification.packages.catalog import select_parameters


def simulation_input(approved: dict[str, Any], snapshot: RevisionSnapshot) -> BundleTextInput | None:
    """登记仿真只支持已有 legacy 可见测试与固定编译参数。"""
    contract = approved.get("simulation")
    if contract is None:
        return None
    design = contract["design"]
    body = snapshot.body
    if body.top_module != design or snapshot.revision.verification_package != "legacy":
        raise InvalidRequestError("设计版本必须匹配登记仿真的 top 和 legacy 验证包")
    parameters = select_parameters(design, "legacy", None)
    if any(parameters.get(name) != value for name, value in body.parameters.items()):
        raise InvalidRequestError("版本中的编译参数与登记仿真不一致")
    try:
        return BundleTextInput.model_validate({
            "top": body.top_module,
            "entry_file": body.entry_file,
            "files": [{"path": file.path, "role": file.role, "text": file.text} for file in body.files],
            "include_dirs": body.include_dirs,
            "parameters": parameters,
        })
    except ValidationError as exc:
        raise InvalidRequestError("版本不能转换为登记仿真的 RTL 工程") from exc


def lint_input(snapshot: RevisionSnapshot) -> BundleTextInput:
    """静态检查精确使用提交的文件、top 和参数，没有 Golden 或宿主回退。"""
    body = snapshot.body
    return BundleTextInput(
        top=body.top_module, entry_file=body.entry_file, include_dirs=body.include_dirs,
        parameters=body.parameters,
        files=tuple(SourceText(path=file.path, role=file.role, text=file.text) for file in body.files),
    )


def verify_job_binding(
    job: JobRecord, *, approved: dict[str, Any], bindings: RunBindingService
) -> VerifiedBinding:
    """只按本次 job_id + scope 查绑定，不允许借用 base run 或推断 head。"""
    raw = job.request.get("design_binding")
    if raw is None:
        raise DesignBindingRequiredError("作业未绑定设计版本")
    try:
        reference = DesignBindingRef.from_payload(raw)
        fingerprint = bound_request_hash(
            approved, revision_id=reference.design_revision_id,
            snapshot_hash=reference.snapshot_hash, resources=job.requested,
        )
        if job.request != dict(approved, design_binding=reference.payload()) or job.request_hash != fingerprint:
            raise DesignBindingInvalidError("批准负载或作业指纹不一致")
    except ValidationError as exc:
        raise DesignBindingInvalidError("作业设计绑定引用格式非法") from exc
    try:
        return bindings.verify(run_id=job.job_id, scope=job.scope, reference=reference)
    except ResourceNotFoundError as exc:
        # 统一区分绑定行不存在和已绑定版本不存在（后者属于输入漂移）。
        if "revision_id" in exc.context:
            raise DesignBindingInvalidError("绑定引用的设计版本不存在") from exc
        raise DesignBindingRequiredError("当前工作区内没有该作业的绑定") from exc
    except StorageBackendError:
        raise
    except (ArtifactError, ConflictError, ValueError, TypeError, KeyError) as exc:
        raise DesignBindingInvalidError("作业设计绑定或快照校验失败") from exc
