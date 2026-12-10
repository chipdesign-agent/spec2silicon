"""设计管理（阶段十三）：草稿 → 快照 revision → run 绑定。

对外只暴露领域模型、持久化与服务的入口；EDA 动作一律不在这里发生。
"""

from app.design.file_index import (
    DesignFileIndexStore,
    DesignIndexService,
    IndexComparison,
    IndexedFile,
    RebuildReport,
    compare_index,
    index_rows,
)
from app.design.models import (
    DRAFT_SCHEMA_VERSION,
    CommitResult,
    DesignDraftBody,
    DesignFileRow,
    DesignRecord,
    DesignRevisionRecord,
    DraftFile,
    DraftState,
)
from app.design.proposal_link import (
    LinkedProposal,
    ProposalLinkService,
    ProvenanceStatus,
    classify_proposal,
)
from app.design.service import (
    NAMESPACE_PREFIX,
    DesignService,
    RevisionSnapshot,
    build_manifest,
    design_namespace,
)
from app.design.store import DesignStore

__all__ = [
    "DRAFT_SCHEMA_VERSION",
    "NAMESPACE_PREFIX",
    "CommitResult",
    "DesignDraftBody",
    "DesignFileIndexStore",
    "DesignFileRow",
    "DesignIndexService",
    "DesignRecord",
    "DesignRevisionRecord",
    "DesignService",
    "DesignStore",
    "DraftFile",
    "DraftState",
    "IndexComparison",
    "IndexedFile",
    "LinkedProposal",
    "ProposalLinkService",
    "ProvenanceStatus",
    "RebuildReport",
    "RevisionSnapshot",
    "build_manifest",
    "classify_proposal",
    "compare_index",
    "design_namespace",
    "index_rows",
]
