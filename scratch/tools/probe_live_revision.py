"""隔离验收：只发送固定计数器及其真实 ORFS 指标，拒绝其他设计。"""
import sys
from datetime import UTC, datetime
from uuid import uuid4

from app.design.asset_revision_service import AssetRevisionService
from app.design.ledger import RevisionLedgerStore
from app.design.ledger_service import RevisionLedgerService
from app.design.models import DesignDraftBody, DesignRecord
from app.tools.eda.orfs_manager import OrfsRunManager, _default_runner_factory
from app.tools.eda.physical_risk import (RtlConfirmation, baseline_for, collect_physical_risk,
                                         derive_physical_rtl, review_physical, sha256_of)
from scratch.tools.inspect_aster_physical import OrfsRunStore, artifacts, db, scope
from scratch.tools.p5_live_probe import CFG, FILES, load_env_file

RTL = "module probe(input clk, output reg [15:0] q); always @(posedge clk) q<=q+1; endmodule"
PATH = 'rtl/probe.sv'
ACTOR = 'user:local-admin'
runs = OrfsRunStore(db)


def seed() -> str:
    now = datetime.now(UTC)
    did = uuid4().hex
    body = DesignDraftBody.model_validate(dict(schema=3, design_id=did, top_module='probe',
        entry_file=PATH, files=[dict(path=PATH, text=RTL)], include_dirs=['.'], parameters={},
        design_configuration={'verification_package': 'legacy'}))
    record = DesignRecord(design_id=did, scope=scope, design_key='live-probe-'+did[:8],
        source='user', status='active', display_name='Live RTL probe', top_module='probe',
        head_revision_id=None, head_seq=0, draft_version=0, draft_checksum=None,
        created_by=ACTOR, created_at=now, updated_at=now)
    ledger = RevisionLedgerStore(db)
    design = ledger.create(record, draft=body)
    rev = RevisionLedgerService(ledger, artifacts).commit(scope=scope, design=design, body=body,
        expected_draft_version=0, actor=ACTOR, now=now, message='Live probe').revision
    manager = OrfsRunManager(store=runs, artifacts=artifacts,
        runner_factory=_default_runner_factory(artifacts), autostart=False, max_inflight=1)
    key = uuid4().hex
    manager.submit(scope=scope, run_id=key, design_id=did, revision_id=rev.design_revision_id,
        rtl_path=PATH, requested_by=ACTOR, rtl_source=RTL.encode(), top='probe', platform='sky130hd',
        clock_port='clk', clock_period_ns=100, core_utilization=40, timeout_s=900)
    print('ORFS', key, flush=True)
    manager.drain()
    return key


def verify(key: str) -> None:
    run = runs.get(scope=scope, run_id=key)
    assert run and run.top_module == 'probe' and run.status == 'succeeded', run.reason if run else key
    service = AssetRevisionService(db, artifacts)

    def read(rid: str) -> tuple[str | None, bytes]:
        snap = service.read(scope=scope, design_id=run.design_id, revision_id=rid)
        src, _ = service.documents(snap)
        ref = next(f.artifact for f in src.files if f.path == PATH)
        data = artifacts.read_authoritative_bytes(ref)
        assert sha256_of(data) == ref.checksum
        print(rid, ref.checksum, flush=True)
        return snap.revision.parent_revision_id, data

    before = read(run.revision_id)[1]
    if before != RTL.encode() or run.params['rtl_ref']['checksum'] != sha256_of(before):
        raise ValueError('非验收样本')
    evidence = collect_physical_risk(run_id=key, revision_id=run.revision_id, status=run.status, report=run.report)
    env: dict[str, str] = {}
    load_env_file(CFG / FILES[0], env=env, override=True)
    env['LLM_MODE'] = 'live'
    try:
        result = review_physical(evidence, "请修改 RTL，只把 q+1 改为 q+16'd1，逐字匹配，不改其他字符。trial 和 placement 为 null，evidence 用空数组。",
            env=env, rtl_excerpt=RTL, rtl_data=before, change=True, baseline=baseline_for(run, None, PATH))
    except Exception as exc:
        raise RuntimeError(type(exc).__name__) from None
    print('mode', result.mode, flush=True)
    if result.mode.lower() != 'live' or not result.rtl_preview or result.rtl_preview.edit.apply(RTL) != RTL.replace('q+1', "q+16'd1"):
        raise ValueError('拒绝非预期提案')
    confirmation = RtlConfirmation(confirmed=True, preview=result.rtl_preview)
    child = derive_physical_rtl(service, scope, run, confirmation.preview, ACTOR)
    assert child == derive_physical_rtl(service, scope, run, confirmation.preview, ACTOR)
    parent, after = read(child)
    assert child != parent == run.revision_id and read(parent)[1] == before
    assert after == RTL.replace('q+1', "q+16'd1").encode() and sha256_of(after) == confirmation.preview.checksum
    print('已核对父子版本、幂等与 MinIO 源码；未仿真')


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('必须启用检查')
    verify(seed() if sys.argv[1] == 'seed' else sys.argv[1])