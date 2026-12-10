"""P5b 真 MySQL 的补丁事实链：登记 → 审批 → 派生子 Run 的事务契约。

单元层（``tests/unit/test_patch_models.py``）盯契约形状；这一层盯落库以后的事实：

* 登记内容幂等：同一份改动登记两次只有一条提案；
* 批准是行锁内 CAS：并发双批准只有一个 APPLIED，另一个 refused 也留真实一行；
* 父 Run 取消 / head 前进 / protected 基准被改 → 迟到的批准必须拒，提案失效；
* reverify 派生新 Revision（不覆盖用户草稿）＋新 Plan＋子 Run，重复点击同一个子 Run；
* 世代与 LLM 预算上限在登记口就挡住；父 Run 的失败结论全程不被改写（红线 1/6/9）。

失败 Run 的落库脚手架与 ``test_unified_reports_mysql.py`` 同一形状：真实 Manifest
字节入桶＋账本行＋权威指针；这里不产生任何 PASS 结论。
"""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.design.asset_revision_service import AssetRevisionService
from app.design.binding import BindingStore, RunBindingService
from app.design.ledger import RevisionLedgerStore
from app.design.ledger_service import RevisionLedgerService
from app.design.models import DesignDraftBody, DesignRecord
from app.design.revision_assets import AssetCommitRequest, AssetRevisionSnapshot, DraftPreconditions
from app.design.source_draft import SourceDraft
from app.design.structure import StructureDocument
from app.errors import ConflictError, InvalidRequestError, ResourceNotFoundError
from app.events.store import EventStore
from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind
from app.models.rtl_bundle import text_bundle_digest
from app.scheduling.models import ResourceRequest
from app.scheduling.quota import QuotaStore
from app.security.scope import ResourceScope
from app.storage.artifact_store import sha256_of
from app.storage.unified_artifacts import (
    MANIFEST_FILENAME,
    MANIFEST_NAME,
    RunManifestObject,
    UnifiedArtifactBytes,
)
from app.verification.patch_models import (
    DecisionOutcome,
    PatchAction,
    ProposalState,
)
from app.verification.patch_service import PatchService
from app.verification.patch_store import PatchStore
from app.verification.plan_models import (
    AgentRepairPolicy,
    AssetRole,
    PlanAsset,
    PlanAssets,
    PlanInputPin,
    StageProvider,
)
from app.verification.task_models import VerificationPlanBody
from app.verification.task_service import VerificationTaskService
from app.verification.task_store import VerificationTaskStore
from app.verification.workflow_store import VerificationWorkflowStore
from app.workflow.unified.models import LogicalRun, RunState, StageKind
from app.workflow.unified.orchestrator import Orchestrator
from app.workflow.unified.profiles import ManagedRunSubmission
from app.workflow.unified.runs import LogicalRunStore, RunService
from tests.support.unified_mysql import UnifiedMySQLFixture, isolated_unified_storage

pytestmark = pytest.mark.storage_docker

ACTOR = "user:it-patch"
ENTRY_TEXT = "module fifo(input clk); endmodule\n"
PATCHED_TEXT = "module fifo(input clk); // agent fix\nendmodule\n"
RESOURCES = ResourceRequest(cpus=1, memory_mib=2048, timeout_s=300)
IMAGE = "sha256:" + "ab" * 32
TB_PATH = "verification/fifo_test.py"
TB_CHECKSUM = text_bundle_digest({TB_PATH: "test"})


def _now() -> datetime:
    return datetime.now(UTC)


def _scope() -> ResourceScope:
    return ResourceScope.workspace_scope("it-patch", "chip", f"w-{uuid4().hex[:12]}", ACTOR)


def _body(design_id: str, text: str = ENTRY_TEXT) -> DesignDraftBody:
    return DesignDraftBody.model_validate({
        "schema": 3, "design_id": design_id, "top_module": "fifo", "entry_file": "rtl/fifo.sv",
        "files": [{"path": "rtl/fifo.sv", "text": text}], "include_dirs": ["."],
        "parameters": {"DATA_WIDTH": 8, "DEPTH": 16},
        "design_configuration": {"verification_package": "legacy"},
    })


def _design(design_id: str, scope: ResourceScope) -> DesignRecord:
    now = _now()
    return DesignRecord(
        design_id=design_id, scope=scope, design_key=f"fifo-{uuid4().hex[:8]}", source="user",
        status="active", display_name="FIFO", top_module="fifo", head_revision_id=None,
        head_seq=0, draft_version=0, draft_checksum=None, created_by=ACTOR, created_at=now,
        updated_at=now,
    )


class Harness:
    """真 MySQL 上的补丁服务装配；提交链走生产 ManagedRunSubmission。"""

    def __init__(self, opened: UnifiedMySQLFixture, *, agent: AgentRepairPolicy | None = None,
                 text: str = ENTRY_TEXT, assets: PlanAssets | None = None, identity2: bool = False,
                 rich_assets: bool = False) -> None:
        self.opened = opened
        self.scope = _scope()
        self.design_id = uuid4().hex
        database = opened.database
        self.ledger = RevisionLedgerStore(database)
        self.designs = RevisionLedgerService(self.ledger, opened.artifacts)
        design = self.ledger.create(_design(self.design_id, self.scope), draft=_body(self.design_id, text))
        self.designs.commit(
            scope=self.scope, design=design, body=_body(self.design_id, text), expected_draft_version=0,
            actor=ACTOR, now=_now(), message="init",
        )
        if identity2:
            self.asset_revisions = AssetRevisionService(database, opened.artifacts)
            draft = self.ledger.draft(scope=self.scope, design_id=self.design_id)
            source, structure = self.asset_revisions.drafts.adopt_legacy(
                scope=self.scope, design_id=self.design_id, actor=ACTOR, now=_now(),
                expected_version=draft.version, expected_checksum=draft.checksum,
            )
            if rich_assets:
                source, structure = self.enrich_assets(source, structure)
            self.asset_revisions.commit(
                scope=self.scope, design_id=self.design_id,
                request=AssetCommitRequest(source_version=source.version, source_checksum=source.prepared.checksum,
                                           structure_version=structure.version,
                                           structure_checksum=structure.prepared.checksum),
                actor=ACTOR, now=_now(), idempotency_key="identity2-base",
            )
        head = self.ledger.get(scope=self.scope, design_id=self.design_id)
        assert head is not None and head.head_revision_id is not None
        self.base_revision_id = str(head.head_revision_id)

        task_store = VerificationTaskStore(database)
        self.tasks = VerificationTaskService(
            task_store, self.ledger, workflow_keys={("managed-simulation", 1)},
        )
        self.plan_body = VerificationPlanBody(
            profile="managed-simulation", profile_version=1, resources=RESOURCES,
            top_module="fifo", accept_clamp=False,
        )
        task, plan = self.tasks.create(
            scope=self.scope, design_id=self.design_id, task_key="patch", name="Patch",
            description="p5b lineage contract", actor=ACTOR, now=_now(),
            initial_plan=self.plan_body, initial_message="v1",
        )
        self.task_id = task.task_id
        self.plan_version_id = plan.plan_version_id

        self.pins = VerificationWorkflowStore(database)
        pin = PlanInputPin(
            revision_id=self.base_revision_id, resources=RESOURCES, top_module="fifo",
            providers=(StageProvider(stage=StageKind.SIMULATION, backend="local", recipe="default"),),
            assets=assets or PlanAssets(
                files=(PlanAsset(path=TB_PATH, role=AssetRole.TESTBENCH,
                                 checksum=TB_CHECKSUM, size_bytes=8),),
                expected_tests=1,
            ),
            agent=agent or AgentRepairPolicy(),
            seed=7 if agent is not None and agent.enabled else None,
        )
        self.pins.pin_plan(
            scope=self.scope, design_id=self.design_id, task_id=self.task_id,
            plan_version_id=self.plan_version_id, pin=pin, actor=ACTOR, now=_now(),
        )
        self.runs = LogicalRunStore(database, verification_tasks=task_store)
        self.submissions = ManagedRunSubmission(
            RunService(self.designs, self.runs), QuotaStore(database), image_id=IMAGE,
            verification_tasks=self.tasks, plan_pins=self.pins,
        )
        self.store = PatchStore(database)
        self.service = PatchService(
            database=database, store=self.store, runs=self.runs, ledger=self.ledger,
            designs=self.designs, tasks=self.tasks, pins=self.pins,
            submissions=self.submissions, artifacts=opened.artifacts,
        )
        self.objects = UnifiedArtifactBytes(opened.artifacts)

    def enrich_assets(self, source_state, structure_state):
        documents = self.asset_revisions.objects
        source = documents.load(source_state.prepared)
        namespace = f"design-{self.design_id}"
        payload = source.payload()
        for path, role, text in (("rtl/z_pkg.sv", "source", "package fifo_pkg; endpackage\r\n"),
                                 ("rtl/constants.svh", "header", "`define FIFO_TEST 1\n")):
            ref = documents.artifacts.put_text(run_id=namespace, name=uuid4().hex, text=text,
                                               filename=path.rsplit("/", 1)[-1], kind=ArtifactKind.RTL)
            payload["files"].append({"path": path, "role": role, "artifact": ref.model_dump(mode="json"),
                                     "file_digest": ref.checksum, "size_bytes": ref.size_bytes})
        payload["compile_order"] = ["rtl/z_pkg.sv", "rtl/fifo.sv"]
        assertion = documents.artifacts.put_text(run_id=namespace, name="assertion", text="assert (1);\n",
                                                  kind=ArtifactKind.REPORT)
        payload["constraints"] = [{"name": "fixed", "digest": assertion.checksum}]
        payload["assets"] = [{"path": "checks/fifo.sva", "role": "constraint", "constraint_name": "fixed",
                              "checksum": assertion.checksum, "size_bytes": assertion.size_bytes,
                              "artifact": assertion.model_dump(mode="json")}]
        graph = StructureDocument.model_validate({
            "design_id": self.design_id,
            "blocks": {"b1": {"id": "b1", "name": "fifo", "kind": "external",
                              "ports": [{"id": "clk", "name": "clk", "direction": "input", "width": 1}],
                              "external_source": {"path": "rtl/fifo.sv", "module": "fifo",
                                                  "checksum": source.files[0].file_digest}}},
            "block_order": ["b1"],
        })
        mapping = documents.artifacts.put_json(run_id=namespace, name="mapping", payload={"regions": []})
        payload["generation"] = [{"path": "rtl/fifo.sv", "source_checksum": source.files[0].file_digest,
                                  "structure_semantic_checksum": graph.semantic_checksum,
                                  "generator_version": "test@1", "mapping": mapping.model_dump(mode="json")}]
        states = []
        for state, document in ((source_state, SourceDraft.model_validate(payload)), (structure_state, graph)):
            states.append(self.asset_revisions.drafts.save(
                scope=self.scope, document=document, expected_version=state.version,
                expected_checksum=state.prepared.checksum, actor=ACTOR, now=_now(),
            ))
        return tuple(states)

    # --------------------------------------------------------------- 写侧脚手架

    def submit(self, key: str, *, revision_id: str | None = None,
               plan_version_id: str | None = None) -> LogicalRun:
        return self.submissions.submit(
            scope=self.scope, actor=ACTOR, design_id=self.design_id,
            design_revision_id=revision_id or self.base_revision_id,
            profile="managed-simulation", version=1, idempotency_key=key,
            resources=RESOURCES, top_module="fifo",
            verification_task_id=self.task_id,
            verification_plan_version_id=plan_version_id or self.plan_version_id,
        ).run

    def fail(self, run_id: str) -> None:
        """按生产 finalize 的形状落一个真实 FAILED 代次：字节入桶＋账本＋权威指针。"""
        run = self.runs.get(scope=self.scope, run_id=run_id)
        assert run is not None
        value = {
            "schema_version": 2, "generation": 1,
            "run": run.model_dump(mode="json", exclude={"manifest", "finished_at", "generation", "state"}),
            "state": RunState.FAILED.value,
            "stages": [{"stage_id": "simulation", "state": "FAILED", "reason": "sim_failed",
                        "job": None, "publication": None}],
        }
        data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ref = ArtifactRef(
            run_id=run_id, name=MANIFEST_NAME, version=1, filename=MANIFEST_FILENAME,
            kind=ArtifactKind.REPORT, media_type="application/json", checksum=sha256_of(data),
            size_bytes=len(data), created_at=run.created_at,
        )
        self.objects.stage_manifest(RunManifestObject(scope=self.scope, ref=ref), data)
        moment = _now()
        with self.opened.database.transaction() as conn:
            self.opened.database.execute(
                conn, "INSERT INTO platform_unified_run_manifests "
                      "(run_id,generation,scope_key,state,ref_json,published_at) VALUES (%s,%s,%s,%s,%s,%s)",
                (run_id, 1, self.scope.scope_key, RunState.FAILED.value, ref.model_dump_json(),
                 moment.replace(tzinfo=None)),
            )
            self.opened.database.execute(
                conn, "UPDATE platform_unified_runs SET state='FAILED',manifest_ref_json=%s,"
                      "generation=1,finished_at=%s WHERE run_id=%s AND scope_key=%s",
                (ref.model_dump_json(), (moment + timedelta(seconds=1)).replace(tzinfo=None),
                 run_id, self.scope.scope_key),
            )
            self.opened.database.execute(
                conn, "UPDATE platform_unified_stages SET state='FAILED',reason='sim_failed' "
                      "WHERE run_id=%s AND stage_id='simulation'", (run_id,),
            )

    def failed_run(self, key: str) -> LogicalRun:
        run = self.submit(key)
        self.fail(run.run_id)
        refreshed = self.runs.get(scope=self.scope, run_id=run.run_id)
        assert refreshed is not None and refreshed.manifest is not None
        return refreshed

    def register(self, run_id: str, proposed: dict[str, str] | None = None, **kwargs):
        return self.service.register(
            scope=self.scope, actor=ACTOR, run_id=run_id, stage_id="simulation",
            proposed={"rtl/fifo.sv": PATCHED_TEXT} if proposed is None else proposed,
            now=_now(), **kwargs,
        )

    def approve(self, run_id: str, proposal_id: str, expected_version: int = 0, comment: str = ""):
        return self.service.decide(
            scope=self.scope, actor=ACTOR, run_id=run_id, proposal_id=proposal_id,
            action=PatchAction.APPROVE, expected_version=expected_version, comment=comment, now=_now(),
        )

    def reverify(self, run_id: str, proposal_id: str):
        return self.service.reverify(
            scope=self.scope, actor=ACTOR, run_id=run_id, proposal_id=proposal_id, now=_now(),
        )

    def update_run(self, run_id: str, **columns: object) -> None:
        names = ", ".join(f"{column}=%s" for column in columns)
        with self.opened.database.transaction() as conn:
            self.opened.database.execute(
                conn, f"UPDATE platform_unified_runs SET {names} WHERE run_id=%s AND scope_key=%s",
                (*columns.values(), run_id, self.scope.scope_key),
            )


@pytest.fixture(scope="module")
def unified_mysql(tmp_path_factory: pytest.TempPathFactory) -> Iterator[UnifiedMySQLFixture]:
    # Manifest 字节走 UnifiedArtifactBytes，必须真 MinIO（原子条件创建），本地桶不够。
    root = tmp_path_factory.mktemp("unified-patch-mysql")
    with isolated_unified_storage(root, ready_ledger=True) as opened:
        yield opened


def test_full_chain_register_approve_reverify_and_replay(unified_mysql: UnifiedMySQLFixture) -> None:
    fx = Harness(unified_mysql)
    parent = fx.failed_run("p5b-chain")
    draft_before = fx.ledger.get(scope=fx.scope, design_id=fx.design_id)
    assert draft_before is not None

    proposal, created = fx.register(parent.run_id)
    assert created is True and proposal.state is ProposalState.PROPOSED
    assert proposal.generation == 1 and proposal.base_revision_id == fx.base_revision_id
    pinned = fx.runs.input_pin(scope=fx.scope, run_id=parent.run_id)
    assert pinned is not None and proposal.base_pin_sha256 == pinned.checksum
    # 验证包不在 Revision 内：protected 基准必须是 Plan 冻结的期望摘要。
    assert [(item.path, item.checksum) for item in proposal.protected_inputs] == [(TB_PATH, TB_CHECKSUM)]
    replay, created = fx.register(parent.run_id)
    assert created is False and replay.proposal_id == proposal.proposal_id

    ref, data = fx.service.patch_bytes(scope=fx.scope, run_id=parent.run_id, proposal_id=proposal.proposal_id)
    assert json.loads(data)["files"] == {"rtl/fifo.sv": PATCHED_TEXT}
    diff_ref, diff = fx.service.diff_bytes(
        scope=fx.scope, run_id=parent.run_id, proposal_id=proposal.proposal_id, path="rtl/fifo.sv")
    assert b"+module fifo(input clk); // agent fix" in diff and diff_ref.checksum == sha256_of(diff)

    decision, approved = fx.approve(parent.run_id, proposal.proposal_id)
    assert decision.outcome is DecisionOutcome.APPLIED and decision.reason_code == ""
    assert approved.state is ProposalState.APPROVED and approved.decision_version == 1
    replay_decision, _ = fx.approve(parent.run_id, proposal.proposal_id)
    assert replay_decision.decision_id == decision.decision_id  # 同请求重放同一行
    late, still = fx.approve(parent.run_id, proposal.proposal_id, expected_version=1, comment="again")
    assert late.outcome is DecisionOutcome.REFUSED and late.reason_code == "STATE_NOT_APPROVABLE"
    assert still.state is ProposalState.APPROVED and still.decision_version == 1

    receipt = fx.reverify(parent.run_id, proposal.proposal_id)
    assert receipt.reused_existing is False and receipt.generation == 1
    assert receipt.new_revision_id != fx.base_revision_id
    child = fx.runs.get(scope=fx.scope, run_id=receipt.child_run_id)
    assert child is not None and child.state is RunState.QUEUED
    assert child.design_revision_id == receipt.new_revision_id
    child_pin = fx.runs.input_pin(scope=fx.scope, run_id=receipt.child_run_id)
    assert child_pin is not None and child_pin.plan_pin is not None
    assert child_pin.plan_pin.revision_id == receipt.new_revision_id
    assert child_pin.plan_version_id == receipt.plan_version_id != fx.plan_version_id
    # 派生不覆盖用户草稿：正文摘要一字不动，只推进 head 与 draft_version。
    after = fx.ledger.get(scope=fx.scope, design_id=fx.design_id)
    assert after is not None and after.head_revision_id == receipt.new_revision_id
    assert after.draft_checksum == draft_before.draft_checksum
    assert after.draft_version > draft_before.draft_version
    # 父 Run 的失败结论原样保留（红线 1/9）。
    parent_after = fx.runs.get(scope=fx.scope, run_id=parent.run_id)
    assert parent_after is not None and parent_after.state is RunState.FAILED
    assert parent_after.manifest is not None and parent_after.manifest.checksum == parent.manifest.checksum

    again = fx.reverify(parent.run_id, proposal.proposal_id)
    assert again.reused_existing is True and again.child_run_id == receipt.child_run_id
    assert again.new_revision_id == receipt.new_revision_id
    edges = fx.store.children(scope=fx.scope, parent_run_id=parent.run_id)
    assert len(edges) == 1 and edges[0].decision_id == decision.decision_id
    derived = [item for item in fx.tasks.list_plans(
        scope=fx.scope, design_id=fx.design_id, task_id=fx.task_id)
        if item.message.startswith("reverify:")]
    assert len(derived) == 1 and derived[0].plan_version_id == receipt.plan_version_id


@pytest.mark.parametrize("rich_assets", [False, True])
def test_identity2_child_preserves_assets_and_drafts(unified_mysql, rich_assets):
    fx = Harness(unified_mysql, identity2=True, rich_assets=rich_assets)
    service = fx.asset_revisions
    before = {kind: service.drafts.read(scope=fx.scope, design_id=fx.design_id, kind=kind)
              for kind in ("source", "structure")}
    parent = fx.failed_run("identity2-parent")
    proposal, _ = fx.register(parent.run_id)
    fx.approve(parent.run_id, proposal.proposal_id)
    receipt = fx.reverify(parent.run_id, proposal.proposal_id)
    child = service.read(scope=fx.scope, design_id=fx.design_id, revision_id=receipt.new_revision_id)
    base = service.read(scope=fx.scope, design_id=fx.design_id, revision_id=fx.base_revision_id)
    assert isinstance(child, AssetRevisionSnapshot) and isinstance(base, AssetRevisionSnapshot)
    assert child.revision.parent_revision_id == fx.base_revision_id
    assert child.identity.snapshot_hash != base.identity.snapshot_hash
    assert child.source.assets == base.source.assets
    assert child.source.generation == base.source.generation
    assert child.source.compile_order == base.source.compile_order
    assert child.source_ref.version == 0 and child.source_ref.base_revision_id == fx.base_revision_id
    if rich_assets:
        assert len(child.source.assets) == len(child.source.generation) == 1
        assert child.source.divergent_files == ("rtl/fifo.sv",) and not base.source.divergent_files
        assert child.structure_ref.version == 0 and child.structure_ref != base.structure_ref
        expected = base.structure.payload()
        expected["blocks"]["b1"]["external_source"]["checksum"] = sha256_of(PATCHED_TEXT.encode())
        assert child.structure == StructureDocument.model_validate(expected)
        assert child.source.files[1:] == base.source.files[1:]
    else:
        assert child.structure == base.structure and child.structure_ref == base.structure_ref
    for kind, value in before.items():
        assert service.drafts.read(scope=fx.scope, design_id=fx.design_id, kind=kind) == value
    bindings = BindingStore(unified_mysql.database)
    binding = bindings.get(run_id=receipt.child_run_id, scope=fx.scope)
    verified = RunBindingService(designs=fx.designs, bindings=bindings).verify(
        run_id=receipt.child_run_id, scope=fx.scope, reference=binding.reference(),
    )
    assert verified.snapshot.manifest["schema_version"] == 2
    assert verified.snapshot.texts["rtl/fifo.sv"] == PATCHED_TEXT
    assert verified.snapshot.revision.snapshot_hash == child.identity.snapshot_hash
    assert verified.snapshot.body.compile_order == child.source.compile_order
    assert fx.reverify(parent.run_id, proposal.proposal_id).child_run_id == receipt.child_run_id
    assert fx.runs.get(scope=fx.scope, run_id=parent.run_id) == parent
    # Revision 专属候选文档也必须能显式恢复；这一步不新增 Revision。
    expected_heads = DraftPreconditions(
        source_version=before["source"][0].version, source_checksum=before["source"][0].prepared.checksum,
        structure_version=before["structure"][0].version, structure_checksum=before["structure"][0].prepared.checksum,
    )
    restored = service.restore(
        scope=fx.scope, design_id=fx.design_id, revision_id=receipt.new_revision_id,
        expected=expected_heads, confirmation=True, accept_legacy_absent=True,
        actor=ACTOR, now=_now(), idempotency_key="restore-derived",
    )
    assert restored[0].version == before["source"][0].version + 1
    assert service.drafts.read(scope=fx.scope, design_id=fx.design_id, kind="source")[1].assets == child.source.assets
    assert fx.ledger.get(scope=fx.scope, design_id=fx.design_id).head_revision_id == receipt.new_revision_id


@pytest.mark.parametrize("identity2", [False, True])
@pytest.mark.parametrize("boundary", ["append_plan", "pin_plan", "submit", "insert_lineage"])
def test_reverify_recovers_partial_derivation(unified_mysql, monkeypatch, identity2, boundary):
    fx = Harness(unified_mysql, identity2=identity2)
    parent = fx.failed_run("recover-parent")
    proposal, _ = fx.register(parent.run_id)
    fx.approve(parent.run_id, proposal.proposal_id)
    target = {"append_plan": fx.tasks, "pin_plan": fx.pins,
              "submit": fx.submissions, "insert_lineage": fx.store}[boundary]
    with monkeypatch.context() as patch:
        def crash(*args, **kwargs):
            raise RuntimeError("注入派生中断")
        patch.setattr(target, boundary, crash)
        with pytest.raises(RuntimeError, match="派生中断"):
            fx.reverify(parent.run_id, proposal.proposal_id)
    derived_id = fx.ledger.get(scope=fx.scope, design_id=fx.design_id).head_revision_id
    assert derived_id != fx.base_revision_id
    # 重建领域服务，不能依赖内存保存派生结果。
    fx.service = PatchService(
        database=unified_mysql.database, store=fx.store, runs=fx.runs, ledger=fx.ledger,
        designs=fx.designs, tasks=fx.tasks, pins=fx.pins,
        submissions=fx.submissions, artifacts=unified_mysql.artifacts,
    )
    receipt = fx.reverify(parent.run_id, proposal.proposal_id)
    assert receipt.new_revision_id == derived_id
    assert fx.reverify(parent.run_id, proposal.proposal_id).child_run_id == receipt.child_run_id
    assert len(fx.store.children(scope=fx.scope, parent_run_id=parent.run_id)) == 1
    assert fx.runs.get(scope=fx.scope, run_id=parent.run_id) == parent


@pytest.mark.parametrize("identity2", [False, True])
def test_reverify_guard_refuses_competitor_without_invalidating(unified_mysql, monkeypatch, identity2):
    fx = Harness(unified_mysql, identity2=identity2)
    parent = fx.failed_run("concurrent-reverify")
    proposal, _ = fx.register(parent.run_id)
    fx.approve(parent.run_id, proposal.proposal_id)
    original = fx.tasks.append_plan
    attempts = []

    def compete(*args, **kwargs):
        # 已提交 Revision，但 Plan 尚未落库：另一连接不得将提案误判为 head 漂移。
        with pytest.raises(ConflictError) as caught:
            fx.reverify(parent.run_id, proposal.proposal_id)
        assert caught.value.context["reason"] == "REVERIFY_BUSY"
        attempts.append(caught.value)
        assert fx.store.get(scope=fx.scope, proposal_id=proposal.proposal_id).state is ProposalState.APPROVED
        return original(*args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(fx.tasks, "append_plan", compete)
        result = fx.reverify(parent.run_id, proposal.proposal_id)
    assert len(attempts) == 1
    assert fx.reverify(parent.run_id, proposal.proposal_id).child_run_id == result.child_run_id
    assert len(fx.store.children(scope=fx.scope, parent_run_id=parent.run_id)) == 1


def test_concurrent_approve_has_single_winner(unified_mysql: UnifiedMySQLFixture) -> None:
    fx = Harness(unified_mysql)
    parent = fx.failed_run("p5b-race")
    proposal, _ = fx.register(parent.run_id)
    results: list = []
    errors: list[BaseException] = []
    barrier = threading.Barrier(2)

    def approve(comment: str) -> None:
        try:
            barrier.wait(timeout=5)
            results.append(fx.approve(parent.run_id, proposal.proposal_id, comment=comment))
        except BaseException as exc:  # noqa: BLE001 - 线程必须把异常带回主线程断言
            errors.append(exc)

    workers = [threading.Thread(target=approve, args=(f"reviewer-{i}",), daemon=True) for i in range(2)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(timeout=15)
        assert not worker.is_alive()
    assert not errors
    outcomes = [decision.outcome for decision, _ in results]
    assert outcomes.count(DecisionOutcome.APPLIED) == 1
    assert outcomes.count(DecisionOutcome.REFUSED) == 1
    refused = next(decision for decision, _ in results if decision.outcome is DecisionOutcome.REFUSED)
    assert refused.reason_code in {"CAS_MISMATCH", "STATE_NOT_APPROVABLE"}
    final = fx.store.get(scope=fx.scope, proposal_id=proposal.proposal_id)
    assert final is not None and final.state is ProposalState.APPROVED and final.decision_version == 1
    assert len(fx.store.list_decisions(scope=fx.scope, proposal_id=proposal.proposal_id)) == 2


def test_late_approval_after_cancel_is_refused(unified_mysql: UnifiedMySQLFixture) -> None:
    fx = Harness(unified_mysql)
    parent = fx.failed_run("p5b-cancel")
    proposal, _ = fx.register(parent.run_id)
    fx.update_run(parent.run_id, state=RunState.CANCELED.value)
    decision, closed = fx.approve(parent.run_id, proposal.proposal_id)
    assert decision.outcome is DecisionOutcome.REFUSED and decision.reason_code == "RUN_CANCELED"
    assert closed.state is ProposalState.CANCELED
    with pytest.raises(ConflictError):
        fx.reverify(parent.run_id, proposal.proposal_id)


@pytest.mark.parametrize("approved", [False, True])
def test_cancel_repair_preserves_failed_manifest_and_decisions(unified_mysql, approved):
    fx = Harness(unified_mysql)
    parent = fx.failed_run("cancel-repair")
    proposal, _ = fx.register(parent.run_id)
    if approved:
        fx.approve(parent.run_id, proposal.proposal_id)
    decisions = fx.store.list_decisions(scope=fx.scope, proposal_id=proposal.proposal_id)
    orchestration = Orchestrator(unified_mysql.database)
    canceled = orchestration.request_cancellation(scope=fx.scope, run_id=parent.run_id)
    assert canceled.state is RunState.FAILED and canceled.manifest == parent.manifest
    assert canceled.cancel_requested_at is not None
    assert canceled.finished_at == parent.finished_at and canceled.generation == parent.generation
    assert fx.store.get(scope=fx.scope, proposal_id=proposal.proposal_id).state is ProposalState.CANCELED
    assert fx.store.list_decisions(scope=fx.scope, proposal_id=proposal.proposal_id) == decisions
    decision, _ = fx.approve(parent.run_id, proposal.proposal_id, comment="late")
    assert decision.outcome is DecisionOutcome.REFUSED
    with pytest.raises(ConflictError):
        fx.reverify(parent.run_id, proposal.proposal_id)
    with pytest.raises(ConflictError):
        fx.register(parent.run_id, proposed={"rtl/fifo.sv": PATCHED_TEXT + "// late\n"})
    assert not fx.store.children(scope=fx.scope, parent_run_id=parent.run_id)
    orchestration.request_cancellation(scope=fx.scope, run_id=parent.run_id)
    events = EventStore(unified_mysql.database).list(scope=fx.scope, run_id=parent.run_id)
    assert sum(event.kind == "repair_canceled" for event in events) == 1


def test_cancel_failed_run_before_debug_or_proposal_prevents_late_start(unified_mysql):
    fx = Harness(unified_mysql)
    parent = fx.failed_run("cancel-before-debug")
    result = Orchestrator(unified_mysql.database).request_cancellation(scope=fx.scope, run_id=parent.run_id)
    assert result.state is RunState.FAILED and result.cancel_requested_at is not None
    with pytest.raises(ConflictError):
        fx.register(parent.run_id)


@pytest.mark.parametrize("scan", [False, True])
def test_approval_deadline_uses_database_clock(unified_mysql, scan):
    fx = Harness(unified_mysql)
    parent = fx.failed_run("expired-approval")
    proposal, _ = fx.register(parent.run_id)
    with unified_mysql.database.transaction() as conn:
        unified_mysql.database.execute(conn, "UPDATE platform_rtl_patch_proposals "
            "SET created_at=UTC_TIMESTAMP(6)-INTERVAL 25 HOUR WHERE proposal_id=%s", (proposal.proposal_id,))
    if scan:
        assert fx.store.expire() == 1
        assert fx.store.expire() == 0
    decision, expired = fx.service.decide(
        scope=fx.scope, actor=ACTOR, run_id=parent.run_id, proposal_id=proposal.proposal_id,
        action=PatchAction.APPROVE, expected_version=0, now=datetime(2000, 1, 1, tzinfo=UTC),
    )
    assert decision.outcome is DecisionOutcome.REFUSED and expired.state is ProposalState.EXPIRED
    assert decision.occurred_at.year != 2000
    assert fx.runs.get(scope=fx.scope, run_id=parent.run_id) == parent


def test_cancel_during_derivation_refuses_and_child_has_independent_cancel(unified_mysql, monkeypatch):
    fx = Harness(unified_mysql)
    parent = fx.failed_run("cancel-race")
    proposal, _ = fx.register(parent.run_id)
    fx.approve(parent.run_id, proposal.proposal_id)
    append = fx.tasks.append_plan
    orchestration = Orchestrator(unified_mysql.database)

    def compete(**kwargs):
        with pytest.raises(ConflictError) as caught:
            orchestration.request_cancellation(scope=fx.scope, run_id=parent.run_id)
        assert caught.value.context["reason"] == "REVERIFY_BUSY"
        return append(**kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(fx.tasks, "append_plan", compete)
        receipt = fx.reverify(parent.run_id, proposal.proposal_id)
    child = fx.runs.get(scope=fx.scope, run_id=receipt.child_run_id)
    orchestration.request_cancellation(scope=fx.scope, run_id=parent.run_id)
    assert fx.runs.get(scope=fx.scope, run_id=child.run_id) == child
    assert fx.reverify(parent.run_id, proposal.proposal_id).child_run_id == child.run_id
    events = EventStore(unified_mysql.database).list(scope=fx.scope, run_id=parent.run_id)
    assert sum(event.kind == "run_child_created" for event in events) == 1
    assert orchestration.request_cancellation(scope=fx.scope, run_id=child.run_id).state is RunState.CANCELED


def test_cancel_does_not_orphan_submitted_child_before_lineage(unified_mysql, monkeypatch):
    fx = Harness(unified_mysql)
    parent = fx.failed_run("cancel-incomplete")
    proposal, _ = fx.register(parent.run_id)
    fx.approve(parent.run_id, proposal.proposal_id)
    with monkeypatch.context() as patch:
        def crash(edge):
            raise RuntimeError("谱系写入前中断")
        patch.setattr(fx.store, "insert_lineage", crash)
        with pytest.raises(RuntimeError):
            fx.reverify(parent.run_id, proposal.proposal_id)
    with pytest.raises(ConflictError) as caught:
        fx.store.cancel_run(scope=fx.scope, run_id=parent.run_id)
    assert caught.value.context["reason"] == "REVERIFY_INCOMPLETE"
    assert fx.store.get(scope=fx.scope, proposal_id=proposal.proposal_id).state is ProposalState.APPROVED
    assert fx.runs.get(scope=fx.scope, run_id=parent.run_id) == parent
    receipt = fx.reverify(parent.run_id, proposal.proposal_id)
    assert len(fx.store.children(scope=fx.scope, parent_run_id=parent.run_id)) == 1
    fx.store.cancel_run(scope=fx.scope, run_id=parent.run_id)
    assert fx.runs.get(scope=fx.scope, run_id=receipt.child_run_id).state is RunState.QUEUED


def test_head_advance_refuses_approval(unified_mysql: UnifiedMySQLFixture) -> None:
    fx = Harness(unified_mysql)
    parent = fx.failed_run("p5b-head")
    proposal, _ = fx.register(parent.run_id)
    current = fx.ledger.get(scope=fx.scope, design_id=fx.design_id)
    assert current is not None
    edited = _body(fx.design_id, PATCHED_TEXT)
    draft = fx.ledger.put_draft(
        scope=fx.scope, design_id=fx.design_id, body=edited,
        expected_version=current.draft_version, actor=ACTOR, now=_now(),
    )
    fx.designs.commit(
        scope=fx.scope, design=current, body=edited,
        expected_draft_version=draft.version, actor=ACTOR, now=_now(), message="user edit",
    )
    decision, closed = fx.approve(parent.run_id, proposal.proposal_id)
    assert decision.outcome is DecisionOutcome.REFUSED and decision.reason_code == "REVISION_REPLACED"
    assert closed.state is ProposalState.INVALIDATED


def test_protected_binding_tamper_refuses_approval(unified_mysql: UnifiedMySQLFixture) -> None:
    fx = Harness(unified_mysql)
    parent = fx.failed_run("p5b-protected")
    proposal, _ = fx.register(parent.run_id)
    record = fx.pins.get_plan_pin(
        scope=fx.scope, design_id=fx.design_id, plan_version_id=fx.plan_version_id)
    assert record is not None
    payload = record.pin.payload()
    payload["assets"]["files"][0]["checksum"] = text_bundle_digest({TB_PATH: "tampered"})
    with fx.opened.database.transaction() as conn:
        fx.opened.database.execute(
            conn, "UPDATE platform_verification_plan_bindings SET spec_json=%s,checksum=%s "
                  "WHERE plan_version_id=%s AND scope_key=%s",
            (json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
             text_bundle_digest(payload), fx.plan_version_id, fx.scope.scope_key),
        )
    decision, closed = fx.approve(parent.run_id, proposal.proposal_id)
    assert decision.outcome is DecisionOutcome.REFUSED and decision.reason_code == "PROTECTED_INPUT_CHANGED"
    assert closed.state is ProposalState.INVALIDATED


def test_generation_budget_and_limit(unified_mysql: UnifiedMySQLFixture) -> None:
    policy = AgentRepairPolicy(enabled=True, max_generations=1, max_iterations=1, llm_calls_budget=2)
    fx = Harness(unified_mysql, agent=policy)
    parent = fx.failed_run("p5b-gen-parent")
    with pytest.raises(ConflictError, match="BUDGET_EXCEEDED"):
        fx.register(parent.run_id, llm_calls=3)
    proposal, _ = fx.register(parent.run_id, llm_calls=2)
    assert proposal.generation == 1 and proposal.llm_calls == 2
    fx.approve(parent.run_id, proposal.proposal_id)
    receipt = fx.reverify(parent.run_id, proposal.proposal_id)
    fx.fail(receipt.child_run_id)
    with pytest.raises(ConflictError, match="世代上限"):
        fx.register(receipt.child_run_id)


def test_register_rejects_forged_or_empty_patches(unified_mysql: UnifiedMySQLFixture) -> None:
    fx = Harness(unified_mysql)
    queued = fx.submit("p5b-queued")
    with pytest.raises(ConflictError, match="真实失败"):
        fx.register(queued.run_id)
    parent = fx.failed_run("p5b-forged")
    with pytest.raises(InvalidRequestError):
        fx.register(parent.run_id, proposed={})
    with pytest.raises(InvalidRequestError):
        fx.register(parent.run_id, proposed={"rtl/ghost.sv": PATCHED_TEXT})
    with pytest.raises(InvalidRequestError):
        fx.register(parent.run_id, proposed={"rtl/fifo.sv": ENTRY_TEXT})
    with pytest.raises(InvalidRequestError):
        fx.service.register(
            scope=fx.scope, actor=ACTOR, run_id=parent.run_id, stage_id="lint",
            proposed={"rtl/fifo.sv": PATCHED_TEXT}, now=_now(),
        )
    with pytest.raises(ConflictError, match="BUDGET_EXCEEDED"):
        fx.register(parent.run_id, llm_calls=1)  # Agent 关闭时不得声明调用
    assert fx.store.list_for_run(scope=fx.scope, run_id=parent.run_id) == ()


def test_reverify_requires_approval_and_cas(unified_mysql: UnifiedMySQLFixture) -> None:
    fx = Harness(unified_mysql)
    parent = fx.failed_run("p5b-cas")
    proposal, _ = fx.register(parent.run_id)
    with pytest.raises(ConflictError):
        fx.reverify(parent.run_id, proposal.proposal_id)
    stale, unchanged = fx.approve(parent.run_id, proposal.proposal_id, expected_version=9)
    assert stale.outcome is DecisionOutcome.REFUSED and stale.reason_code == "CAS_MISMATCH"
    assert unchanged.state is ProposalState.PROPOSED and unchanged.decision_version == 0
    rejected, closed = fx.service.decide(
        scope=fx.scope, actor=ACTOR, run_id=parent.run_id, proposal_id=proposal.proposal_id,
        action=PatchAction.REJECT, expected_version=0, comment="not convinced", now=_now(),
    )
    assert rejected.outcome is DecisionOutcome.APPLIED and closed.state is ProposalState.REJECTED
    with pytest.raises(ConflictError):
        fx.reverify(parent.run_id, proposal.proposal_id)


def test_patch_scope_isolation(unified_mysql: UnifiedMySQLFixture) -> None:
    fx = Harness(unified_mysql)
    parent = fx.failed_run("p5b-scope")
    proposal, _ = fx.register(parent.run_id)
    other = ResourceScope.workspace_scope("it-patch", "chip", "w-other", ACTOR)
    assert fx.store.get(scope=other, proposal_id=proposal.proposal_id) is None
    with pytest.raises(ResourceNotFoundError):
        fx.service.decide(
            scope=other, actor=ACTOR, run_id=parent.run_id, proposal_id=proposal.proposal_id,
            action=PatchAction.APPROVE, expected_version=0, now=_now(),
        )