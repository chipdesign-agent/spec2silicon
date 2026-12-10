"""为 ORFS 面板的浏览器验收种一个真实设计 + 首个 revision（golden FIFO RTL）。

只落**输入**（设计登记 + 一次 commit），不提交任何 run、不写任何凭据：
ORFS 提交由浏览器在面板上点击完成，后台 ``OrfsRunManager`` 真实驱动容器内的 ORFS。

为什么不用 ``mr_browser_seed``：那个驱动要真跑一次受管仿真并造 FAILED 父 Run +
PROPOSED 提案（十分钟级、且 RTL 是带 bug 的版本）。本验收只需要"面板能选到一个
含真实 RTL 的 revision"，用 golden RTL 才能让 ORFS 的 PPA 口径干净。

由 ``serve_unified_isolated.py --driver`` 在栈就绪后进程内调用。
"""
from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
SEED_FILE = ROOT / "scratch" / "orfs-browser-seed.json"
GOLDEN_RTL = ROOT / "examples" / "fifo" / "rtl" / "fifo.sv"
#: local_token 模式的隐式主体；xtp111 登录后的主体与它相同（app/security/auth_mode.py）。
ACTOR = "user:local-admin"


def _log(message: str) -> None:
    print(f"[orfs-seed] {message}", file=sys.stderr, flush=True)


def run(ctx: dict[str, Any]) -> int:
    from app.design.ledger import RevisionLedgerStore
    from app.design.ledger_service import RevisionLedgerService
    from app.design.models import DesignDraftBody, DesignRecord
    from app.persistence.space_store import SpaceAdminStore

    database = ctx["database"]
    artifacts = ctx["artifacts"]
    scope_tuple = ctx["scope"]
    scope = SpaceAdminStore(database).resolve_workspace(*scope_tuple)
    _log(f"作用域 = {scope.scope_key}（owner={scope.owner}）")

    text = GOLDEN_RTL.read_text(encoding="utf-8")
    design_id = uuid4().hex
    now = datetime.now(UTC)
    body = DesignDraftBody.model_validate({
        "schema": 3,
        "design_id": design_id,
        "top_module": "fifo",
        "entry_file": "rtl/fifo.sv",
        "files": [{"path": "rtl/fifo.sv", "text": text}],
        "include_dirs": ["."],
        "parameters": {"DATA_WIDTH": 8, "DEPTH": 16},
        "design_configuration": {"verification_package": "legacy"},
    })
    record = DesignRecord(
        design_id=design_id,
        scope=scope,
        design_key=f"fifo-orfs-{uuid4().hex[:8]}",
        source="user",
        status="active",
        display_name="FIFO (ORFS 验收)",
        top_module="fifo",
        head_revision_id=None,
        head_seq=0,
        draft_version=0,
        draft_checksum=None,
        created_by=ACTOR,
        created_at=now,
        updated_at=now,
    )

    ledger = RevisionLedgerStore(database)
    service = RevisionLedgerService(ledger, artifacts)
    design = ledger.create(record, draft=body)
    result = service.commit(
        scope=scope, design=design, body=body, expected_draft_version=0,
        actor=ACTOR, now=now, message="orfs-browser-seed",
    )
    revision = result.revision
    _log(
        f"设计 {design_id} / revision {revision.design_revision_id} 已提交："
        f"seq={revision.seq} top={revision.top_module} entry={revision.entry_file} "
        f"files={revision.file_count} bytes={revision.total_bytes}"
    )

    seed = {
        "generated_at": now.isoformat(),
        "scope": list(scope_tuple),
        "scope_key": scope.scope_key,
        "actor": ACTOR,
        "design_id": design_id,
        "revision_id": revision.design_revision_id,
        "top_module": revision.top_module,
        "entry_file": revision.entry_file,
        "rtl_path": "rtl/fifo.sv",
        "rtl_bytes": len(text.encode("utf-8")),
        "snapshot_hash": revision.snapshot_hash,
        "ui_path": (
            f"/workspaces/{scope_tuple[0]}/{scope_tuple[1]}/{scope_tuple[2]}"
            f"/designs/{design_id}/implementation"
        ),
        "note": "ORFS 提交与轮询由浏览器在面板上完成；本文件不含任何凭据。",
    }
    SEED_FILE.write_text(
        json.dumps(seed, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    _log(f"种子已落盘 → {SEED_FILE}")
    _log(f"浏览器走查入口：{seed['ui_path']}")
    return 0


if __name__ == "__main__":
    raise SystemExit("本模块只能由 serve_unified_isolated.py --driver 调用")
