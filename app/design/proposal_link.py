"""LLM 提案与 revision 的关联（阶段十三 P2-A）。

口径来源：``docs/design-provenance-and-revision-diff.md`` §4.3/§4.4。

关联只走一条**可验证**的路径：

    platform_run_design_bindings.list_by_design(design_id)
        → binding.run_id
        → platform_canvas_proposals.list_for_run(run_id)
        → 提案

刻意不做的事：

* **不按设计名猜来源**：``platform_canvas_proposals.design_id`` 是注册设计名
  （``snapshot.design``），不是 32 位十六进制设计 ID，不能拿来当外键；
* **不列 legacy run 的提案**：run 没有 binding 时无法证明它出自本设计的哪个
  revision，按"先证明归属再展示"原则直接不参与列表，而不是标一个猜测的状态；
* **不改提案行**：本模块只读，发现不一致只体现在 ``provenance_status``。

四种结论：

====================  ================================================
``valid``             提案的 ``rtl_checksum`` 等于该 revision entry 文件摘要
``dangling``          binding 指向的 revision 不可见或不属于该设计
``invalid``           提案缺 ``rtl_checksum`` / 索引缺 entry 行 / 摘要不匹配
``legacy``            预留：run 无 binding。按设计列出时不会出现（无法验证归属）
====================  ================================================
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from app.canvas.store import PROPOSAL_LIST_LIMIT, CanvasProposalRecord, CanvasStore
from app.design.binding import BINDING_LIST_LIMIT, BindingStore
from app.design.file_index import DesignFileIndexStore
from app.design.store import DesignStore
from app.errors import InvalidRequestError
from app.models.artifacts import normalize_checksum
from app.security.scope import ResourceScope

ProvenanceStatus = Literal["valid", "legacy", "dangling", "invalid"]

#: ``provenance_reason`` 的固定取值（UI 按码表翻译，不解析自由文本）。
REASON_RTL_MATCHES = "rtl_matches_revision"
REASON_RTL_MISSING = "proposal_rtl_missing"
REASON_RTL_MISMATCH = "proposal_rtl_mismatch"
REASON_INDEX_MISSING = "index_missing"
REASON_REVISION_MISSING = "revision_missing"
REASON_LEGACY_RUN = "run_without_binding"


@dataclass(frozen=True)
class LinkedProposal:
    """一条提案 + 它所在 run 的绑定结论。"""

    proposal: CanvasProposalRecord
    design_revision_id: str
    revision_seq: int | None
    provenance_status: ProvenanceStatus
    provenance_reason: str
    indexed_entry_digest: str | None


def classify_proposal(
    proposal: CanvasProposalRecord, *, entry_digest: str | None
) -> tuple[ProvenanceStatus, str]:
    """按 entry 文件摘要判定提案是否可追溯到 revision。"""

    if proposal.rtl_checksum is None:
        return "invalid", REASON_RTL_MISSING
    if entry_digest is None:
        return "invalid", REASON_INDEX_MISSING
    try:
        actual = normalize_checksum(proposal.rtl_checksum)
    except ValueError:
        return "invalid", REASON_RTL_MISMATCH
    if actual != entry_digest:
        return "invalid", REASON_RTL_MISMATCH
    return "valid", REASON_RTL_MATCHES


class ProposalLinkService:
    """按设计列出"提案 ↔ revision"关联；只读，不做任何修复。"""

    def __init__(
        self,
        *,
        designs: DesignStore,
        index: DesignFileIndexStore,
        bindings: BindingStore,
        canvases: CanvasStore,
    ) -> None:
        self._designs = designs
        self._index = index
        self._bindings = bindings
        self._canvases = canvases

    def for_design(
        self,
        *,
        scope: ResourceScope,
        design_id: str,
        revision_id: str | None = None,
        limit: int = 50,
    ) -> tuple[LinkedProposal, ...]:
        """列出该设计所有 run 上的提案（``created_at`` 倒序），可按 revision 过滤。

        无 binding 的 run（``legacy``）不参与：它的提案无法证明归属本设计，
        列出来就等于用设计名猜测来源。
        """

        if not 1 <= limit <= PROPOSAL_LIST_LIMIT:
            raise InvalidRequestError(f"limit 必须在 1..{PROPOSAL_LIST_LIMIT}", limit=limit)
        links: list[LinkedProposal] = []
        for binding in self._bindings.list_by_design(
            scope=scope, design_id=design_id, limit=BINDING_LIST_LIMIT
        ):
            if revision_id is not None and binding.design_revision_id != revision_id:
                continue
            revision = self._designs.get_revision(
                scope=scope, revision_id=binding.design_revision_id
            )
            if revision is None or revision.design_id != design_id:
                # dangling：绑定还在，但 revision 不可见/不属于该设计。
                for proposal in self._canvases.list_for_run(
                    scope=scope, base_run_id=binding.run_id, limit=limit
                ):
                    links.append(
                        LinkedProposal(
                            proposal=proposal,
                            design_revision_id=binding.design_revision_id,
                            revision_seq=None,
                            provenance_status="dangling",
                            provenance_reason=REASON_REVISION_MISSING,
                            indexed_entry_digest=None,
                        )
                    )
                continue
            entry = self._index.rows_for_revision(
                scope=scope, design_revision_id=revision.design_revision_id
            ).get(revision.entry_file)
            entry_digest = None if entry is None else entry.file_digest
            for proposal in self._canvases.list_for_run(
                scope=scope, base_run_id=binding.run_id, limit=limit
            ):
                status, reason = classify_proposal(proposal, entry_digest=entry_digest)
                links.append(
                    LinkedProposal(
                        proposal=proposal,
                        design_revision_id=revision.design_revision_id,
                        revision_seq=revision.seq,
                        provenance_status=status,
                        provenance_reason=reason,
                        indexed_entry_digest=entry_digest,
                    )
                )
        links.sort(key=lambda item: (item.proposal.created_at, item.proposal.proposal_id), reverse=True)
        return tuple(links[:limit])


__all__ = [
    "REASON_INDEX_MISSING",
    "REASON_LEGACY_RUN",
    "REASON_REVISION_MISSING",
    "REASON_RTL_MATCHES",
    "REASON_RTL_MISMATCH",
    "REASON_RTL_MISSING",
    "LinkedProposal",
    "ProposalLinkService",
    "ProvenanceStatus",
    "classify_proposal",
]
