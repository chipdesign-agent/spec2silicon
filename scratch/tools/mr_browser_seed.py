"""浏览器验收种子：在隔离栈内造一个真实 FAILED 的受管父 Run + 已登记（PROPOSED）补丁提案。

与 ``mr_four_sample.py`` 同一套受管执行链（真实 ``cda-eda`` 容器 + 原生 results.xml 取证），
但只跑到 ``register`` 停在 ``PROPOSED`` 就收口——**审批 / 派生子 Run 交给浏览器点击**，
正是本次验收要走通的路径。配合 ``serve_unified_isolated.py --keep-live`` 使用：种子跑完
栈不退出，同一 Worker 继续为新进程内会话服务，浏览器审批后点 "Create verification child
run" 时由后台 Worker 派生真实容器执行到 PASSED。

红线：父 Run 的失败结论与 manifest 全程不改；protected 资产 checksum 前后一致；
PASS/FAIL 只认容器发布的原生 results.xml 计数。种子只落**非敏感**标识（run/proposal/design
/revision/checksum），绝不写任何登录口令或哈希。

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

# 单个缺陷样本（与 AGENTS.md 四个固定样本一致，这里选一个用于 UI 走查）。
BUG = "bug_full_off_by_one.sv"
EXPECTED_TESTS = 7
TERMINAL = {"PASSED", "FAILED", "BLOCKED", "CANCELED", "TIMEOUT", "OOM", "INTERRUPTED"}
WAIT_S = 600.0
POLL_S = 2.0
SEED_FILE = ROOT / "scratch" / "mr_browser_seed.json"


def _log(msg: str) -> None:
    print(f"[seed] {msg}", file=sys.stderr, flush=True)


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
    """从容器发布的原生 results.xml 取证：计数 + 真实 container_execution_id。"""
    from app.storage.unified_artifacts import UnifiedArtifactBytes
    from app.tools.eda.results_xml import assess_results_bytes
    from app.workflow.unified.manifest import RunManifestStore

    artifacts = opened.artifacts
    assert run.manifest is not None, f"run {run.run_id} 无 manifest，容器未发布证据"
    objects = UnifiedArtifactBytes(artifacts)
    store = RunManifestStore(opened.database, objects=objects)
    doc = store.read_document(scope=run.scope, run_id=run.run_id, version=run.manifest.version)
    entry = doc.stage("simulation")
    assert entry is not None and entry.publication is not None, (
        f"run {run.run_id} simulation 阶段没有容器发布的原生证据")
    publication = entry.publication
    out: dict[str, Any] = {
        "run_state": run.state.value,
        "container_execution_id": publication.container_execution_id,
        "has_container_execution_id": bool(publication.container_execution_id),
        "outcome": str(publication.outcome),
        "manifest_checksum": run.manifest.checksum,
    }
    sim = publication.simulation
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
        xml_path = ROOT / "scratch" / f"seed_parent_{run.run_id}.xml"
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
    """由 serve_unified_isolated 在栈就绪后调用；造 FAILED 父 Run + PROPOSED 提案后返回。"""
    from app.persistence.space_store import SpaceAdminStore
    from app.verification.patch_models import ProposalState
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

    # 让补丁脚手架的提交走真实受管镜像与 Worker 同作用域（否则 Worker 领不到）。
    tpl.IMAGE = image
    tpl._scope = lambda: worker_scope  # type: ignore[assignment]
    tdm.POLICY = tdm.AgentRepairPolicy(enabled=True, max_generations=2, max_iterations=2,
                                       llm_calls_budget=2)

    opened = UnifiedMySQLFixture(database=db, artifacts=artifacts,
                                 container_name=ctx.get("mysql_container", ""))
    protected = assets()

    buggy = (EXAMPLE / "bugs" / BUG).read_text(encoding="utf-8")
    fixed_text = _apply_golden_fix(buggy, EDITS[BUG])
    fx = tpl.Harness(opened, agent=tdm.POLICY, text=buggy, assets=protected)
    assert fx.scope.scope_key == worker_scope.scope_key, "Harness 作用域与 Worker 不一致"

    parent = fx.submit("browser-seed-parent-" + BUG)
    # 后台统一 Worker 的 run_once→reconcile_pending 自动派发 queued 阶段并跑真实容器；
    # 驱动只等待终态，绝不手工 dispatch。
    parent = _wait_terminal(fx.runs, fx.scope, parent.run_id)
    sim = _read_simulation(opened, parent, EXPECTED_TESTS)
    _log(f"父 Run {parent.run_id} → {sim['run_state']} "
         f"tests={sim.get('tests')} failures={sim.get('failures')} "
         f"container={sim['has_container_execution_id']}")

    if parent.state.value != "FAILED" or sim.get("failures", 0) <= 0 or not sim["has_container_execution_id"]:
        _log("父 Run 不是真实 FAILED（含真实 container_execution_id），种子上游失败")
        return 1

    proposal, created = fx.register(parent.run_id, proposed={"rtl/fifo.sv": fixed_text}, llm_calls=0)
    if proposal.state is not ProposalState.PROPOSED:
        _log(f"提案状态不是 PROPOSED：{proposal.state.value}")
        return 1
    _log(f"登记提案 {proposal.proposal_id}（state=PROPOSED, created={created}），停在待审批")

    seed = {
        "generated_at": datetime.now(UTC).isoformat(),
        "runtime": "managed-docker-worker",
        "bug": BUG,
        "scope": list(scope_tuple),
        "scope_key": worker_scope.scope_key,
        "parent_run_id": parent.run_id,
        "proposal_id": proposal.proposal_id,
        "proposal_state": proposal.state.value,
        "design_id": proposal.design_id,
        "base_revision_id": proposal.base_revision_id,
        "decision_version": proposal.decision_version,
        "generation": proposal.generation,
        "parent": sim,
        "protected_digest": protected.protected_digest,
        "ui_path": f"/workspaces/{scope_tuple[0]}/{scope_tuple[1]}/{scope_tuple[2]}"
                   f"/runs/{parent.run_id}",
        "expected_child": {"state": "PASSED", "tests": EXPECTED_TESTS, "failures": 0},
        "note": "审批与派生子 Run 由浏览器点击完成；口令等凭据绝不写入本文件。",
    }
    SEED_FILE.write_text(json.dumps(seed, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    _log(f"种子已落盘 → {SEED_FILE}")
    _log(f"浏览器走查入口：{seed['ui_path']}")
    return 0


if __name__ == "__main__":
    raise SystemExit("本模块只能由 serve_unified_isolated.py --driver 调用")
