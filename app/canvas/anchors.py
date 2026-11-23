"""节点锚点的服务端重建与身份校验（F 批）。

客户端只提交 ``node_id`` 与身份摘要；锚点里的文件、诊断位置、日志与证据一律
从已归档报告重建。任何 graph/bundle/file checksum 不一致都按 409 处理，
不尝试"尽量匹配"。
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping

from app.canvas.models import (
    AnchorFile,
    NodeAnchor,
    RunSnapshot,
    StageSnapshot,
)
from app.canvas.projection import EXECUTION_STATUS
from app.errors import ConflictError, InvalidRequestError, ResourceNotFoundError
from app.models.artifacts import ArtifactKind
from app.security.scope import ResourceScope


def digest(payload: object) -> str:
    """稳定 JSON 指纹，统一 ``sha256:`` 前缀。"""

    data = json.dumps(payload, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":")).encode("utf-8")
    return "sha256:" + hashlib.sha256(data).hexdigest()


def graph_revision(snapshot: RunSnapshot) -> str:
    """执行图身份：run + 完整工程 + 每条阶段结论与证据。

    Canvas 布局/缩放/折叠不写入这里；只有底层执行产物变化才会改变。
    """

    stages = [
        {
            "stage": item.stage,
            "attempt": item.attempt,
            "status": item.status,
            "rtl_checksum": item.rtl_checksum,
            "bundle_digest": item.bundle_digest,
            "artifacts": [
                {"uri": ref.uri, "checksum": ref.checksum} for ref in item.artifacts
            ],
            "locations": [
                {
                    "path": location.path,
                    "line": location.line,
                    "column": location.column,
                    "evidence": location.evidence.checksum,
                }
                for location in item.source_locations
            ],
        }
        for item in sorted(snapshot.stages, key=lambda item: (item.stage, item.attempt))
    ]
    return digest(
        {
            "schema": "canvas.graph.v1",
            "run_id": snapshot.run_id,
            "design": snapshot.design,
            "specification": snapshot.specification_digest,
            "bundle": snapshot.bundle_digest,
            "rtl": snapshot.rtl_checksum,
            "entry_file": snapshot.entry_file,
            "stages": stages,
        }
    )


def _stage(snapshot: RunSnapshot, node_id: str) -> StageSnapshot | None:
    stage, _, attempt = node_id.partition(".")
    for item in snapshot.stages:
        if item.stage == stage and str(item.attempt) == attempt:
            return item
    return None


def _files_for(snapshot: RunSnapshot, item: StageSnapshot | None) -> tuple[AnchorFile, ...]:
    """锚点文件：诊断位置涉及的路径；无诊断时退到入口源文件。"""

    if item is None or item.stage == "spec":
        return ()
    bundle = {entry.path: entry for entry in snapshot.bundle_files}
    paths: list[str] = []
    for location in item.source_locations:
        if location.path not in paths:
            paths.append(location.path)
    if not paths and snapshot.entry_file is not None:
        paths.append(snapshot.entry_file)
    files: list[AnchorFile] = []
    for path in paths:
        entry = bundle.get(path)
        if entry is None:
            continue
        files.append(
            AnchorFile(
                path=path,
                role=entry.role,
                artifact=entry.artifact,
                checksum=entry.artifact.checksum,
                version=entry.artifact.version,
            )
        )
    return tuple(files)


def _execution_status(item: StageSnapshot | None) -> str:
    if item is None:
        return "idle"
    return EXECUTION_STATUS.get(item.status, "unknown")


def build_anchor(snapshot: RunSnapshot, *, scope: ResourceScope, node_id: str) -> NodeAnchor:
    """重建单个节点锚点；没有可信来源时保留为不可执行。"""

    if not scope.executable:
        raise InvalidRequestError("锚点只属于工作区级作用域")
    revision = graph_revision(snapshot)
    item = _stage(snapshot, node_id)
    if item is None:
        stage, _, attempt = node_id.partition(".")
        if not attempt.isdigit():
            raise InvalidRequestError("node_id 非法", node_id=node_id)
        stage_name = stage
        attempt_value = int(attempt)
        if stage_name not in snapshot.required_stages:
            raise ResourceNotFoundError("节点不属于当前执行图", node_id=node_id)
    else:
        stage_name = item.stage
        attempt_value = item.attempt
    files = _files_for(snapshot, item)
    status = _execution_status(item)
    evidence = () if item is None else tuple(
        {location.evidence.uri: location.evidence for location in item.source_locations}.values()
    )
    artifacts = () if item is None else item.artifacts
    logs = tuple(ref for ref in artifacts if ref.kind is ArtifactKind.LOG)
    assertions = () if item is None or item.stage != "formal" else item.formal_tasks
    reason = _reason(snapshot, item, files, status)
    anchor_payload = {
        "run_id": snapshot.run_id,
        "node_id": node_id,
        "revision": revision,
        "files": [
            {"path": file.path, "checksum": file.checksum, "version": file.version}
            for file in files
        ],
        "evidence": sorted(ref.checksum for ref in artifacts),
    }
    executable = not reason
    return NodeAnchor(
        anchor_id="anchor-" + digest(anchor_payload)[7:31],
        tenant=scope.tenant,
        project=scope.project,
        workspace=scope.workspace,
        owner=scope.owner,
        design_id=snapshot.design,
        run_id=snapshot.run_id,
        node_id=node_id,
        stage=stage_name,
        attempt=attempt_value,
        graph_revision=revision,
        bundle_digest=snapshot.bundle_digest,
        rtl_checksum=snapshot.rtl_checksum,
        files=files,
        source_locations=() if item is None else item.source_locations,
        logs=logs,
        evidence=evidence,
        assertions=assertions,
        assertion_source="formal_task" if assertions else "none",
        execution_status=status,  # type: ignore[arg-type]
        executable=executable,
        reason="" if executable else reason,
    )


def _reason(
    snapshot: RunSnapshot,
    item: StageSnapshot | None,
    files: tuple[AnchorFile, ...],
    status: str,
) -> str:
    if item is None:
        return "该阶段尚未执行，没有可用于局部改进的证据"
    if item.stage == "spec":
        return "规格阶段不提供 RTL 局部动作；接口或行为变化请新建 run"
    if status in {"idle", "unknown"}:
        return "节点状态未知，不能建立可执行锚点"
    if not snapshot.bundle_files:
        return "报告缺少完整 RTL 工程清单，无法定位文件与 checksum"
    if not files:
        return "没有可核对的 RTL 文件（缺少诊断位置或入口文件）"
    if item.rtl_checksum is None:
        return "该阶段未绑定候选 RTL checksum"
    return ""


def build_anchors(snapshot: RunSnapshot, *, scope: ResourceScope) -> tuple[NodeAnchor, ...]:
    """为已执行与未执行的 required 节点各建一个锚点。"""

    node_ids = [f"{item.stage}.{item.attempt}" for item in snapshot.stages]
    present = {f"{item.stage}" for item in snapshot.stages}
    for stage in snapshot.required_stages:
        if stage not in present:
            node_ids.append(f"{stage}.0")
    return tuple(build_anchor(snapshot, scope=scope, node_id=node) for node in node_ids)


def anchor_for(snapshot: RunSnapshot, *, scope: ResourceScope, node_id: str) -> NodeAnchor:
    return build_anchor(snapshot, scope=scope, node_id=node_id)


def verify_node_request(
    snapshot: RunSnapshot,
    *,
    scope: ResourceScope,
    node_id: str,
    graph_revision_value: str,
    bundle_digest: str | None,
) -> NodeAnchor:
    """校验客户端持有的执行图身份；过期一律 409。"""

    anchor = anchor_for(snapshot, scope=scope, node_id=node_id)
    current = graph_revision(snapshot)
    if graph_revision_value != current or anchor.graph_revision != current:
        raise ConflictError(
            "graph_revision 已过期，请重新加载 Canvas",
            node_id=node_id,
            expected=current,
        )
    if bundle_digest != snapshot.bundle_digest:
        raise ConflictError(
            "bundle_digest 与当前 run 的工程清单不一致",
            node_id=node_id,
            expected=snapshot.bundle_digest,
        )
    return anchor


def verify_file_claims(
    snapshot: RunSnapshot,
    claims: Mapping[str, tuple[int, str]],
) -> None:
    """校验 patch 的 base 文件身份；未知路径或 checksum 漂移分别报错。"""

    bundle = {entry.path: entry for entry in snapshot.bundle_files}
    for path, (version, checksum) in claims.items():
        entry = bundle.get(path)
        if entry is None:
            raise InvalidRequestError("patch 只能修改锚点所在工程的 RTL 文件", path=path)
        if entry.artifact.version != version:
            raise ConflictError("文件版本已变化，请重新加载 Canvas", path=path,
                                expected=entry.artifact.version)
        if entry.artifact.checksum != checksum:
            raise ConflictError("文件 checksum 已变化，请重新加载 Canvas", path=path,
                                expected=entry.artifact.checksum)


__all__ = [
    "anchor_for",
    "build_anchor",
    "build_anchors",
    "digest",
    "graph_revision",
    "verify_file_claims",
    "verify_node_request",
]
