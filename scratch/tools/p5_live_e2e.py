"""P5 live 闭环：用真实 LLM_MODE=live 跑一次 Debug→提案→审批→子 Run→原生 XML。

复用生产 DebugService/PatchService + 真 MySQL/MinIO 容器 + 真 Verilator/Cocotb。
与 replay 用例的唯一区别：模型响应来自真实推理（deepseek-v4.1-flash），不是手写录制。

诚实归档（红线 1/4/9）：
* 结果只来自真实执行；trace 必须显示 mode=="live"，否则视为非 live，直接判失败；
* 父 FAILED Run 与其 manifest 不因子 Run 结果改写；
* 模型可能产出非法/错误补丁 → EXHAUSTED 或子 Run 仍失败，都按实情记录，绝不改测试掩盖；
* 不回显任何凭据。
"""
from __future__ import annotations

import json
import sys
import tempfile
import traceback
from datetime import UTC, datetime
from pathlib import Path

from app.errors import LLMUnavailableError
from app.runtime.env import load_env_file
from app.verification.debug_service import DebugService, resolve_debug_model
from app.verification.debug_store import DebugExecutionStore
from app.verification.plan_models import AgentRepairPolicy
from app.workflow.unified.manifest import RunManifestStore
from tests.integration.test_debug_execution_mysql import EDITS, EXAMPLE, assets, local_simulation
from tests.integration.test_patch_lineage_mysql import ACTOR, Harness
from tests.support.unified_mysql import isolated_unified_storage

CFG = Path.home() / ".config" / "chipdesign-agent"
WHICH = "env.qianwen"
BASE = "https://maas.qianwenaiapi.com/compatible-mode/v1"
ROOT = Path("/mnt/c/Users/aw/IdeaProjects/chipdesign-agent")
EVIDENCE = ROOT / "scratch/p5_live_evidence.json"
# 修复预算只是给模型更多由反馈驱动的回合（不是放宽正确性）；世代上限仍守 2。
LIVE_POLICY = AgentRepairPolicy(enabled=True, max_generations=2, max_iterations=4, llm_calls_budget=4)


def live_env() -> dict[str, str]:
    env: dict[str, str] = {}
    load_env_file(CFG / WHICH, env=env, override=True)
    env["LLM_MODE"] = "live"
    env["LLM_BASE_URL"] = BASE
    env.pop("LLM_RECORD_DIR", None)
    return env


def live_service(fx, env):
    model = resolve_debug_model(env=env, scope=fx.scope, model_ref=None, providers=None, settings=None)
    service = DebugService(
        store=DebugExecutionStore(fx.opened.database), runs=fx.runs,
        manifests=RunManifestStore(fx.opened.database, objects=fx.objects), designs=fx.designs,
        patches=fx.service, proposals=fx.store, artifacts=fx.opened.artifacts, models=lambda *_: model)
    return service, model


def run_one(bug: str) -> dict[str, object]:
    print(f"[live] start bug={bug}", flush=True)
    record: dict[str, object] = {"bug": bug, "llm_mode": "live", "llm_base": BASE,
                                 "started_at": datetime.now(UTC).isoformat(), "isolation": "none",
                                 "runtime_boundary": "test-harness-not-managed-container"}
    protected = assets()
    with tempfile.TemporaryDirectory() as td:
        with isolated_unified_storage(Path(td), ready_ledger=True) as opened:
            fx = Harness(opened, agent=LIVE_POLICY, text=(EXAMPLE / "bugs" / bug).read_text(), assets=protected)
            parent = fx.submit("p5-live-" + bug)
            failed, _pub = local_simulation(fx, parent)
            print(f"[live] parent sim done tests={failed.summary.counts.tests} "
                  f"failures={failed.summary.counts.failures}", flush=True)
            record["failed_tests"] = failed.summary.counts.tests
            record["failed_failures"] = failed.summary.counts.failures
            record["failed_skipped"] = failed.summary.counts.skipped
            record["parent_run_id"] = parent.run_id
            parent = fx.runs.get(scope=fx.scope, run_id=parent.run_id)
            record["parent_state"] = parent.state.value
            parent_manifest = parent.manifest
            service, model = live_service(fx, live_env())
            record["model"] = model.pin.model
            queued = service.start(scope=fx.scope, run_id=parent.run_id, stage_id="simulation", actor=ACTOR)
            record["queued_status"] = queued.status
            final = service.execute(scope=fx.scope, run_id=parent.run_id)
            print(f"[live] debug execute status={final.status} calls={final.calls}", flush=True)
            record["debug_status"] = final.status
            record["debug_calls"] = final.calls
            trace = service.trace(scope=fx.scope, run_id=parent.run_id)
            modes = [c.get("mode") for c in trace["calls"]]
            record["trace_modes"] = modes
            record["call_outcomes"] = [c.get("outcome") for c in trace["calls"]]
            record["feedback"] = final.checkpoint.feedback
            record["live_verified"] = all(m == "live" for m in modes) and bool(modes)
            if final.status != "PROPOSED" or not final.proposal_id:
                record["outcome"] = "NO_PROPOSAL"
                record["note"] = "模型未产出可登记补丁（结构非法或预算耗尽），诚实记失败。"
                return record
            record["proposal_id"] = final.proposal_id
            fx.approve(parent.run_id, final.proposal_id)
            receipt = fx.reverify(parent.run_id, final.proposal_id)
            child = fx.runs.get(scope=fx.scope, run_id=receipt.child_run_id)
            record["child_run_id"] = child.run_id
            passed, child_pub = local_simulation(fx, child)
            record["child_verdict"] = passed.summary.verdict.value
            record["child_tests"] = passed.summary.counts.tests
            record["child_failures"] = passed.summary.counts.failures
            record["child_skipped"] = passed.summary.counts.skipped
            record["child_results_xml"] = str(passed.results_path)
            record["failed_results_xml"] = str(failed.results_path)
            unchanged = fx.runs.get(scope=fx.scope, run_id=parent.run_id)
            record["parent_state_after"] = unchanged.state.value
            record["parent_manifest_unchanged"] = unchanged.manifest == parent_manifest
            record["child_state"] = fx.runs.get(scope=fx.scope, run_id=child.run_id).state.value
            record["assets_unchanged"] = assets() == protected
            closed = (passed.summary.verdict.value == "PASS" and passed.summary.counts.failures == 0
                      and passed.summary.counts.tests == 7 and record["live_verified"]
                      and record["parent_state_after"] == "FAILED" and record["parent_manifest_unchanged"]
                      and record["assets_unchanged"])
            record["outcome"] = "CLOSED_LIVE_PASS" if closed else "LIVE_RAN_NOT_CLOSED"
            return record


def main() -> int:
    bug = sys.argv[1] if len(sys.argv) > 1 else "bug_write_when_full.sv"
    if bug not in EDITS:
        print(f"unknown bug {bug}; choices: {list(EDITS)}")
        return 2
    try:
        rec = run_one(bug)
        rec["error"] = None
    except (LLMUnavailableError, Exception) as exc:  # noqa: BLE001
        rec = {"bug": bug, "outcome": "ERROR", "error": f"{type(exc).__name__}: {exc}",
               "traceback": traceback.format_exc(limit=8)}
    rec["finished_at"] = datetime.now(UTC).isoformat()
    EVIDENCE.write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8")
    (ROOT / f"scratch/p5_live_evidence_{bug}.json").write_text(
        json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: rec[k] for k in rec if k != "traceback"}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
