"""受管 Runtime 四样本闭环驱动（真实 docker 容器执行，非 isolation:none）。

在 ``serve_unified_isolated.py`` 已装配好的隔离栈内运行（一次性 MySQL + MinIO +
v3 应用 + 真实统一 Worker + ``cda-eda`` 受管镜像），对 AGENTS.md 规定的四个固定
缺陷样本各跑一遍：

    缺陷 RTL → 受管容器真实仿真（真实 FAILED）
      → PatchService 登记候选补丁（金样修复文本，非实时模型推理，如实标注）
      → 审批 → reverify 派生子 Run
      → 受管容器真实仿真（真实 PASSED 7/0/0）

红线取证（1/4/9）：
* PASS/FAIL 只认容器发布进 MinIO+MySQL 的原生 ``results.xml`` 计数，退出码不算数；
* 父 Run 的失败结论与其 manifest 全程不被子 Run 改写；
* 测试台 / Reference Model 等 protected 资产 checksum 前后一致；
* 父子仿真都带**真实** ``container_execution_id``（来自容器执行登记），
  与 P5c 的 ``isolation: none`` 测试脚手架明确区分；
* 候选补丁文本来自金样修复（``EDITS``），不谎称为 live 模型产出。

本模块只提供 ``run(ctx)``，由 ``serve_unified_isolated.py --driver`` 在栈就绪后调用。
"""
from __future__ import annotations

import json
import sys
import time
import traceback
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

BUGS = (
    "bug_full_off_by_one.sv",
    "bug_fwft_dout.sv",
    "bug_write_when_full.sv",
    "bug_reset_keeps_dout.sv",
)
TERMINAL = {"PASSED", "FAILED", "BLOCKED", "CANCELED", "TIMEOUT", "OOM", "INTERRUPTED"}
WAIT_S = 600.0
POLL_S = 2.0
EVIDENCE = ROOT / "scratch" / "mr_four_sample_evidence.json"


def _log(msg: str) -> None:
    print(f"[mr4] {msg}", file=sys.stderr, flush=True)


def _wait_terminal(runs, scope, run_id: str) -> Any:
    deadline = time.monotonic() + WAIT_S
    run = runs.get(scope=scope, run_id=run_id)
    while time.monotonic() < deadline:
        run = runs.get(scope=scope, run_id=run_id)
        if run is not None and run.state.value in TERMINAL:
            return run
        time.sleep(POLL_S)
    return runs.get(scope=scope, run_id=run_id)


def _read_simulation(opened, run, expected_tests: int) -> dict[str, Any]:
    """从容器发布的原生 results.xml 取证：计数 + 真实 container_execution_id。

    Run Manifest 与证据字节走统一隔离布局（``_unified_run_manifests/v1/...``、
    ``_unified_evidence/v1/...``），必须经 ``RunManifestStore`` /
    ``UnifiedArtifactBytes.read_verified`` 读取；直接用 ``ArtifactStore.read_bytes``
    会落到历史 ``<run_id>/...`` 键，读不到容器真正发布的字节。
    """
    from app.storage.unified_artifacts import UnifiedArtifactBytes
    from app.tools.eda.results_xml import assess_results_bytes
    from app.workflow.unified.manifest import RunManifestStore

    artifacts = opened.artifacts
    assert run.manifest is not None, f"run {run.run_id} 无 manifest，容器未发布证据"
    objects = UnifiedArtifactBytes(artifacts)
    store = RunManifestStore(opened.database, objects=objects)
    doc = store.read_document(scope=run.scope, run_id=run.run_id, version=run.manifest.version)
    entry = doc.stage("simulation")
    assert entry is not None, f"run {run.run_id} manifest 里没有 simulation 阶段"
    publication = entry.publication
    assert publication is not None, (
        f"run {run.run_id} simulation 阶段没有容器发布的原生证据（publication 为空）")
    container_execution_id = publication.container_execution_id
    sim = publication.simulation
    out: dict[str, Any] = {
        "run_state": run.state.value,
        "container_execution_id": container_execution_id,
        "has_container_execution_id": bool(container_execution_id),
        "outcome": str(publication.outcome),
    }
    if sim is not None:
        ref = sim.result
        xml = objects.read_verified(ref)
        counts = assess_results_bytes(xml, expected_tests=expected_tests).counts
        out.update({
            "tests": counts.tests,
            "failures": counts.failures,
            "skipped": counts.skipped,
            "result_checksum": ref.checksum,
        })
        xml_path = ROOT / "scratch" / f"mr4_{run.run_id}_{'pass' if counts.failures == 0 else 'fail'}.xml"
        xml_path.write_bytes(xml)
        out["results_xml"] = str(xml_path)
    return out


def _apply_golden_fix(source: str, edits: list[tuple[str, str]]) -> str:
    fixed = source
    for search, replace in edits:
        if search not in fixed:
            raise RuntimeError(f"金样替换锚点缺失：{search!r}")
        fixed = fixed.replace(search, replace, 1)
    if fixed == source:
        raise RuntimeError("金样修复未改变正文")
    return fixed


def run(ctx: dict[str, Any]) -> int:
    """由 serve_unified_isolated 在栈就绪后调用；ctx 提供 db/artifacts/settings/scope/image。"""
    from app.persistence.space_store import SpaceAdminStore
    from app.security.scope import ResourceScope  # noqa: F401  (类型引用)
    from app.verification.patch_models import DecisionOutcome, ProposalState
    import tests.integration.test_patch_lineage_mysql as tpl
    import tests.integration.test_debug_execution_mysql as tdm
    from tests.integration.test_debug_execution_mysql import EDITS, EXAMPLE, assets
    from tests.support.unified_mysql import UnifiedMySQLFixture

    db = ctx["database"]
    artifacts = ctx["artifacts"]
    image = ctx["image"]
    scope_tuple = ctx["scope"]

    worker_scope = SpaceAdminStore(db).resolve_workspace(*scope_tuple)
    _log(f"worker scope = {worker_scope.scope_key}")

    # 让生产补丁脚手架的提交走真实受管镜像与 Worker 同作用域（否则 Worker 领不到）。
    tpl.IMAGE = image
    tpl._scope = lambda: worker_scope  # type: ignore[assignment]
    tdm.POLICY = tdm.AgentRepairPolicy(enabled=True, max_generations=2, max_iterations=2,
                                       llm_calls_budget=2)

    opened = UnifiedMySQLFixture(database=db, artifacts=artifacts, container_name=ctx.get("mysql_container", ""))

    protected = assets()
    _log(f"protected assets digest = {protected.protected_digest}")

    results: list[dict[str, Any]] = []
    for bug in BUGS:
        rec: dict[str, Any] = {"bug": bug, "runtime": "managed-docker",
                               "llm_mode": "none(golden-register)",
                               "started_at": datetime.now(UTC).isoformat()}
        try:
            buggy = (EXAMPLE / "bugs" / bug).read_text(encoding="utf-8")
            fixed_text = _apply_golden_fix(buggy, EDITS[bug])
            fx = tpl.Harness(opened, agent=tdm.POLICY, text=buggy, assets=protected)
            scope = fx.scope
            assert scope.scope_key == worker_scope.scope_key, "Harness 作用域与 Worker 不一致"

            parent = fx.submit("mr4-parent-" + bug)
            # 后台统一 Worker 的 run_once→reconcile_pending 会自动派发 queued 阶段并跑真实容器；
            # 驱动只等待终态，绝不手工 dispatch（否则与 Worker 竞争，且已派发时返回 False）。
            parent = _wait_terminal(fx.runs, scope, parent.run_id)
            rec["parent_run_id"] = parent.run_id
            rec["parent"] = _read_simulation(opened, parent, 7)
            rec["parent_manifest"] = parent.manifest.checksum if parent.manifest else None
            if parent.state.value != "FAILED" or rec["parent"].get("failures", 0) <= 0:
                rec["outcome"] = "PARENT_NOT_REAL_FAIL"
                results.append(rec)
                continue
            if not rec["parent"]["has_container_execution_id"]:
                rec["outcome"] = "PARENT_NO_CONTAINER_ID"
                results.append(rec)
                continue

            proposal, created = fx.register(parent.run_id, proposed={"rtl/fifo.sv": fixed_text}, llm_calls=0)
            rec["proposal_id"] = proposal.proposal_id
            rec["proposal_created"] = created
            rec["proposal_state"] = proposal.state.value
            if proposal.state is not ProposalState.PROPOSED:
                rec["outcome"] = "NO_PROPOSAL"
                results.append(rec)
                continue

            decision, approved = fx.approve(parent.run_id, proposal.proposal_id)
            rec["decision_outcome"] = decision.outcome.value
            if decision.outcome is not DecisionOutcome.APPLIED:
                rec["outcome"] = "APPROVE_REFUSED"
                results.append(rec)
                continue

            receipt = fx.reverify(parent.run_id, proposal.proposal_id)
            child = fx.runs.get(scope=scope, run_id=receipt.child_run_id)
            rec["child_run_id"] = receipt.child_run_id
            # 子 Run 由 reverify 落成 QUEUED，同样交给后台 Worker 派发真实容器；驱动只等终态。
            child = _wait_terminal(fx.runs, scope, receipt.child_run_id)
            rec["child"] = _read_simulation(opened, child, 7)
            rec["child_state"] = fx.runs.get(scope=scope, run_id=receipt.child_run_id).state.value

            unchanged = fx.runs.get(scope=scope, run_id=parent.run_id)
            rec["parent_state_after"] = unchanged.state.value
            rec["parent_manifest_unchanged"] = (
                unchanged.manifest is not None and unchanged.manifest.checksum == rec["parent_manifest"])
            rec["assets_unchanged"] = assets() == protected

            child_ok = (rec["child_state"] == "PASSED"
                        and rec["child"].get("tests") == 7
                        and rec["child"].get("failures") == 0
                        and rec["child"].get("has_container_execution_id"))
            closed = (child_ok and rec["parent_state_after"] == "FAILED"
                      and rec["parent_manifest_unchanged"] and rec["assets_unchanged"]
                      and rec["child"].get("result_checksum") != rec["parent"].get("result_checksum"))
            rec["outcome"] = "CLOSED_MANAGED_PASS" if closed else "MANAGED_RAN_NOT_CLOSED"
        except BaseException as exc:  # noqa: BLE001 - 单样本失败不阻断其余，如实记录
            rec["outcome"] = "ERROR"
            rec["error"] = f"{type(exc).__name__}: {exc}"
            rec["traceback"] = traceback.format_exc(limit=10)
            _log(f"{bug} 异常：{rec['error']}")
        finally:
            rec["finished_at"] = datetime.now(UTC).isoformat()
            results.append(rec)
            _log(f"{bug} → {rec.get('outcome')}")

    passed = sum(1 for r in results if r["outcome"] == "CLOSED_MANAGED_PASS")
    summary = {
        "generated_at": datetime.now(UTC).isoformat(),
        "runtime": "managed-docker-worker",
        "image": image,
        "scope": list(scope_tuple),
        "worker_scope_key": worker_scope.scope_key,
        "proposal_source": "golden-register (not live LLM)",
        "total": len(results),
        "closed": passed,
        "samples": results,
    }
    EVIDENCE.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    _log(f"闭环 {passed}/{len(results)}；证据 → {EVIDENCE}")
    for r in results:
        _log(f"  {r['bug']:28} {r['outcome']:22} parent={r.get('parent', {}).get('tests')}? "
             f"child={r.get('child', {}).get('tests')}/{r.get('child', {}).get('failures')} "
             f"container={bool(r.get('child', {}).get('has_container_execution_id'))}")
    return 0 if passed == len(BUGS) else 1
