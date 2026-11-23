"""插件审批与私有组件发布（E 批）。

规则：

* 插件 manifest 只能描述能力、Schema 指纹、镜像 digest 与受限命令名；
  代码必须先在外部审核构建，接口不接受源码上传；
* 批准要求 ``reviewed_build`` 为真；未批准/未审核/已撤销的插件不得进入路由；
* 私有组件发布必须与已批准 manifest 的版本、镜像 digest、Profile 范围一致，
  不允许用同一插件名发布不同二进制；
* 资产包（私有 IP、参考模型、Lint/SVA 规范）以 checksum 登记，不内联内容。
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime

from app.errors import ConflictError, InvalidRequestError, UnsupportedToolError
from app.protocols.models import (
    ComponentRelease,
    PluginManifest,
    PluginStatus,
    ReleaseKind,
    utcnow,
)
from app.registry.models import SHA256_PATTERN

#: 审核状态字段不进入内容 checksum，避免"批准"改写 manifest 身份。
_REVIEW_FIELDS = frozenset(
    {
        "status",
        "reviewed_build",
        "submitted_by",
        "submitted_at",
        "decided_by",
        "decided_at",
    }
)


def manifest_checksum(manifest: PluginManifest) -> str:
    """内容指纹：能力/参数/镜像/Schema/许可 + 插件身份，不含审核状态。"""

    payload = manifest.model_dump(mode="json", exclude=set(_REVIEW_FIELDS))
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    digest = "sha256:" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()
    if not SHA256_PATTERN.match(digest):  # pragma: no cover - 防御性
        raise InvalidRequestError("manifest checksum 生成失败")
    return digest


def submit_manifest(
    manifest: PluginManifest, *, actor: str, now: datetime | None = None
) -> PluginManifest:
    """登记草稿；同一插件版本只能提交一次（冲突由 store 判定）。"""

    if manifest.status is not PluginStatus.DRAFT:
        raise InvalidRequestError("只能提交草稿插件", status=manifest.status.value)
    moment = now or utcnow()
    return PluginManifest.model_validate(
        {
            **manifest.model_dump(),
            "submitted_by": actor,
            "submitted_at": moment,
        }
    )


def approve_manifest(
    manifest: PluginManifest,
    *,
    reviewer: str,
    reviewed_build: bool,
    now: datetime | None = None,
    note: str = "",
) -> PluginManifest:
    """批准插件；必须显式声明已完成构建审核。"""

    if manifest.status is PluginStatus.APPROVED:
        raise ConflictError("插件已批准", plugin_id=manifest.plugin_id)
    if not reviewed_build:
        raise InvalidRequestError(
            "批准前必须完成构建审核（reviewed_build=true）",
            plugin_id=manifest.plugin_id,
        )
    return manifest.decide(
        PluginStatus.APPROVED,
        actor=reviewer,
        now=now or utcnow(),
        reviewed_build=True,
        note=note or manifest.note,
    )


def reject_manifest(
    manifest: PluginManifest,
    *,
    reviewer: str,
    note: str,
    now: datetime | None = None,
) -> PluginManifest:
    if manifest.status is not PluginStatus.DRAFT:
        raise ConflictError("只有草稿可以驳回", plugin_id=manifest.plugin_id)
    if len(note.strip()) < 4:
        raise InvalidRequestError("驳回必须写明原因", plugin_id=manifest.plugin_id)
    return manifest.decide(
        PluginStatus.REJECTED, actor=reviewer, now=now or utcnow(), note=note
    )


def revoke_manifest(
    manifest: PluginManifest,
    *,
    actor: str,
    note: str,
    now: datetime | None = None,
) -> PluginManifest:
    if manifest.status is not PluginStatus.APPROVED:
        raise ConflictError("只有已批准插件可以撤销", plugin_id=manifest.plugin_id)
    if len(note.strip()) < 4:
        raise InvalidRequestError("撤销必须写明原因", plugin_id=manifest.plugin_id)
    return manifest.decide(
        PluginStatus.REVOKED, actor=actor, now=now or utcnow(), note=note
    )


def assert_routable(manifest: PluginManifest) -> None:
    """未批准/未审核/已撤销的插件一律阻塞，不回退到"看起来能用"。"""

    if manifest.routable:
        return
    raise UnsupportedToolError(
        "插件未批准或未完成构建审核，不能进入验证路由",
        plugin_id=manifest.plugin_id,
        version=manifest.version,
        status=manifest.status.value,
        reviewed_build=manifest.reviewed_build,
    )


def create_release(
    plugin: PluginManifest,
    *,
    release_id: str,
    kind: ReleaseKind,
    created_by: str,
    image_digest: str | None = None,
    artifact_checksum: str | None = None,
    profiles: tuple[str, ...] = (),
    source_license: str | None = None,
    now: datetime | None = None,
    note: str = "",
) -> ComponentRelease:
    """按已批准 manifest 生成待审批发布；镜像与版本必须完全一致。"""

    assert_routable(plugin)
    if kind is ReleaseKind.IMAGE:
        if image_digest != plugin.image_digest:
            raise InvalidRequestError(
                "发布镜像 digest 必须与已批准 manifest 一致",
                plugin_id=plugin.plugin_id,
            )
    elif artifact_checksum is None:
        raise InvalidRequestError("资产包发布必须提供 artifact_checksum")
    if source_license is not None and source_license != plugin.source_license:
        raise InvalidRequestError("发布许可证必须与 manifest 一致")
    if plugin.profiles:
        outside = sorted(set(profiles) - set(plugin.profiles))
        if outside:
            raise InvalidRequestError(
                "发布 Profile 超出 manifest 声明范围", profiles=outside
            )
    return ComponentRelease(
        release_id=release_id,
        plugin_id=plugin.plugin_id,
        version=plugin.version,
        kind=kind,
        image_digest=image_digest,
        artifact_checksum=artifact_checksum,
        profiles=profiles,
        source_license=source_license or plugin.source_license,
        created_by=created_by,
        created_at=now or utcnow(),
        note=note,
    )


def approve_release(
    release: ComponentRelease, *, reviewer: str, now: datetime | None = None
) -> ComponentRelease:
    if release.approved:
        raise ConflictError("发布已批准", release_id=release.release_id)
    return release.approve(actor=reviewer, now=now or utcnow())


__all__ = [
    "approve_manifest",
    "approve_release",
    "assert_routable",
    "create_release",
    "manifest_checksum",
    "reject_manifest",
    "revoke_manifest",
    "submit_manifest",
]
