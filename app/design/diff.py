"""Revision Diff 的纯计算（阶段十三 P1-B）。

输入只有两侧**已通过 verify-on-read** 的 :class:`RevisionSnapshot`：

* 不读 run、报告、覆盖率、绑定——"改了什么"与"跑得怎么样"是两个问题；
* 不解析 RTL：结构差异只来自 ``declared_ports``，缺失时如实标 ``unknown``；
* 判据是哈希而非文本：``snapshot_hash`` 相同即 ``identical``，所有差异段清空。

口径来源：``docs/design-provenance-and-revision-diff.md`` §5。
"""

from __future__ import annotations

import difflib
from typing import Any

from app.design.models import DesignDraftBody
from app.design.service import RevisionSnapshot
from app.errors import InvalidRequestError
from app.models.design_diff import (
    DIFF_CONTEXT_LINES,
    MAX_DIFF_FILES,
    MAX_FILE_DIFF_BYTES,
    MAX_TOTAL_DIFF_BYTES,
    ConfigurationChange,
    ConstraintChange,
    ConstraintDiff,
    DesignConfigurationDiff,
    DiffHashes,
    FileChange,
    FileDiff,
    HierarchyDiff,
    ModuleDiff,
    ParameterChange,
    ParameterDiff,
    PortChange,
    PortDiff,
    PortEntry,
    RevisionDiff,
    RevisionSide,
    StructureDiff,
)
from app.models.design_snapshot import text_digest


def diff_snapshots(left: RevisionSnapshot, right: RevisionSnapshot) -> RevisionDiff:
    """比较同一设计的两个 revision；跨设计/跨作用域直接拒绝。"""

    if left.revision.design_id != right.revision.design_id:
        raise InvalidRequestError(
            "只能比较同一设计的两个 revision",
            a=left.revision.design_id,
            b=right.revision.design_id,
        )
    if left.revision.scope.scope_key != right.revision.scope.scope_key:
        raise InvalidRequestError("两个 revision 不属于同一作用域")

    side_a, side_b = _side(left), _side(right)
    identical = side_a.snapshot_hash == side_b.snapshot_hash
    hashes = DiffHashes(
        snapshot_equal=identical,
        files_digest_equal=side_a.files_digest == side_b.files_digest,
        design_config_equal=side_a.design_config_hash == side_b.design_config_hash,
    )
    structure = _structure(left.body, right.body)
    if identical:
        # 哈希相同即内容与配置完全相同：不得再输出任何"差异"（文档 §5.4）。
        return RevisionDiff(
            a=side_a,
            b=side_b,
            identical=True,
            hashes=hashes,
            files=FileDiff(),
            structure=structure,
            constraints=ConstraintDiff(),
            design_configuration=DesignConfigurationDiff(),
        ).sealed()
    files = FileDiff() if hashes.files_digest_equal else _diff_files(left.body, right.body)
    return RevisionDiff(
        a=side_a,
        b=side_b,
        identical=False,
        hashes=hashes,
        files=files,
        structure=structure,
        constraints=_diff_constraints(left.body, right.body),
        design_configuration=_diff_configuration(left.body, right.body),
    ).sealed()


# --------------------------------------------------------------------------- 身份


def _side(snapshot: RevisionSnapshot) -> RevisionSide:
    revision = snapshot.revision
    return RevisionSide(
        revision_id=revision.design_revision_id,
        seq=revision.seq,
        snapshot_hash=revision.snapshot_hash,
        files_digest=revision.files_digest,
        design_config_hash=revision.design_config_hash,
        top_module=revision.top_module,
        verification_package=revision.verification_package,
    )


# --------------------------------------------------------------------------- 文件


def _diff_files(left: DesignDraftBody, right: DesignDraftBody) -> FileDiff:
    old_files = {item.path: item for item in left.files}
    new_files = {item.path: item for item in right.files}
    added = tuple(sorted((path for path in new_files if path not in old_files), key=str.casefold))
    removed = tuple(sorted((path for path in old_files if path not in new_files), key=str.casefold))

    modified: list[FileChange] = []
    total_bytes = 0
    truncated_any = False
    for path in sorted((path for path in old_files if path in new_files), key=str.casefold):
        old, new = old_files[path], new_files[path]
        if old.text == new.text:
            continue
        change = FileChange(
            path=path,
            size_a=len(old.text.encode("utf-8")),
            size_b=len(new.text.encode("utf-8")),
            digest_a=text_digest(old.text),
            digest_b=text_digest(new.text),
        )
        if _is_binary(old.text) or _is_binary(new.text):
            change = change.model_copy(update={"binary": True, "truncated": True})
            truncated_any = True
        elif len(modified) >= MAX_DIFF_FILES or total_bytes >= MAX_TOTAL_DIFF_BYTES:
            change = change.model_copy(update={"truncated": True})
            truncated_any = True
        else:
            hunks = _hunks(old.text, new.text)
            size = sum(len(line.encode("utf-8")) + 1 for line in hunks)
            budget = min(MAX_FILE_DIFF_BYTES, MAX_TOTAL_DIFF_BYTES - total_bytes)
            if size > budget:
                change = change.model_copy(update={"truncated": True})
                truncated_any = True
            else:
                change = change.model_copy(update={"hunks": hunks})
                total_bytes += size
        modified.append(change)
    return FileDiff(
        added=added, removed=removed, modified=tuple(modified), truncated=truncated_any
    )


def _is_binary(text: str) -> bool:
    """草稿只接受 UTF-8 文本；出现 NUL 视为二进制，不做行 diff。"""

    return "\x00" in text


def _hunks(left: str, right: str) -> tuple[str, ...]:
    raw = list(
        difflib.unified_diff(
            left.splitlines(),
            right.splitlines(),
            fromfile="a",
            tofile="b",
            n=DIFF_CONTEXT_LINES,
            lineterm="",
        )
    )
    # 去掉 "--- a" / "+++ b" 两行文件头：响应里已有 a/b 的 revision 身份。
    if len(raw) >= 2 and raw[0].startswith("--- ") and raw[1].startswith("+++ "):
        raw = raw[2:]
    return tuple(raw)


# --------------------------------------------------------------------------- 结构


def _structure(left: DesignDraftBody, right: DesignDraftBody) -> StructureDiff:
    if left.declared_ports is None or right.declared_ports is None:
        missing = [
            name
            for name, body in (("a", left), ("b", right))
            if body.declared_ports is None
        ]
        return StructureDiff(
            source="unknown",
            unverified=True,
            reason=f"declared_ports_missing:{','.join(missing)}",
            hierarchy=HierarchyDiff(),
        )

    modules = ModuleDiff()
    if left.top_module != right.top_module:
        modules = ModuleDiff(added=(right.top_module,), removed=(left.top_module,))

    old_ports = {port.name: port for port in left.declared_ports}
    new_ports = {port.name: port for port in right.declared_ports}
    added = tuple(
        PortEntry(
            module=right.top_module, name=port.name, direction=port.direction, width=port.width
        )
        for name, port in sorted(new_ports.items(), key=lambda item: item[0].casefold())
        if name not in old_ports
    )
    removed = tuple(
        PortEntry(
            module=left.top_module, name=port.name, direction=port.direction, width=port.width
        )
        for name, port in sorted(old_ports.items(), key=lambda item: item[0].casefold())
        if name not in new_ports
    )
    changed: list[PortChange] = []
    for name in sorted(set(old_ports) & set(new_ports), key=str.casefold):
        old, new = old_ports[name], new_ports[name]
        if (old.direction, old.width) != (new.direction, new.width):
            changed.append(
                PortChange(
                    module=right.top_module,
                    name=name,
                    direction_a=old.direction,
                    direction_b=new.direction,
                    width_a=old.width,
                    width_b=new.width,
                )
            )
    reordered = set(old_ports) == set(new_ports) and [port.name for port in left.declared_ports] != [
        port.name for port in right.declared_ports
    ]
    return StructureDiff(
        source="declared",
        unverified=False,
        modules=modules,
        ports=PortDiff(added=added, removed=removed, changed=tuple(changed), reordered=reordered),
        hierarchy=HierarchyDiff(),
    )


# --------------------------------------------------------------------------- 约束


def _diff_constraints(left: DesignDraftBody, right: DesignDraftBody) -> ConstraintDiff:
    old = {item.name: item for item in left.constraints}
    new = {item.name: item for item in right.constraints}
    added = tuple(new[name] for name in sorted(new, key=str.casefold) if name not in old)
    removed = tuple(old[name] for name in sorted(old, key=str.casefold) if name not in new)
    changed = tuple(
        ConstraintChange(
            name=name,
            kind_a=old[name].kind,
            kind_b=new[name].kind,
            digest_a=old[name].digest,
            digest_b=new[name].digest,
        )
        for name in sorted(set(old) & set(new), key=str.casefold)
        if (old[name].kind, old[name].digest) != (new[name].kind, new[name].digest)
    )
    return ConstraintDiff(added=added, removed=removed, changed=changed)


# --------------------------------------------------------------------------- 配置


def _diff_configuration(
    left: DesignDraftBody, right: DesignDraftBody
) -> DesignConfigurationDiff:
    old = _configuration_payload(left)
    new = _configuration_payload(right)
    changed = tuple(
        ConfigurationChange(key=key, a=old.get(key), b=new.get(key))
        for key in sorted(set(old) | set(new))
        if old.get(key) != new.get(key)
    )
    return DesignConfigurationDiff(
        changed=changed, parameters=_diff_parameters(left, right)
    )


def _configuration_payload(body: DesignDraftBody) -> dict[str, Any]:
    """扁平化设计配置，例如 ``formal.depth``；``None`` 整段用裸键表示。"""

    config = body.design_configuration
    payload: dict[str, Any] = {"verification_package": config.verification_package}
    if config.synthesis is None:
        payload["synthesis"] = None
    else:
        payload["synthesis.target"] = config.synthesis.target
        payload["synthesis.clock_period_ns"] = config.synthesis.clock_period_ns
    if config.formal is None:
        payload["formal"] = None
    else:
        payload["formal.mode"] = config.formal.mode
        payload["formal.depth"] = config.formal.depth
        payload["formal.tasks"] = list(config.formal.tasks)
    return payload


def _diff_parameters(left: DesignDraftBody, right: DesignDraftBody) -> ParameterDiff:
    old, new = left.parameters, right.parameters
    added = tuple(sorted(set(new) - set(old)))
    removed = tuple(sorted(set(old) - set(new)))
    changed = tuple(
        ParameterChange(name=name, a=old[name], b=new[name])
        for name in sorted(set(old) & set(new))
        if old[name] != new[name]
    )
    return ParameterDiff(added=added, removed=removed, changed=changed)


__all__ = ["diff_snapshots"]
