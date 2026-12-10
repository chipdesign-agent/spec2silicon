"""P4-7：Formal / Synthesis / Netlist / 后端 / 商业仿真 门禁的 **BLOCKED 真实证据**。

计划 §8 要求这些门禁"现场缺失则标 BLOCKED，不以模拟协议测试替代"。本文件因此不用
夹具、不注入假 finder、不回放脚本：所有结论都来自本机 ``PATH`` 的真实探测与真实
runner 调用。它证明的是两件相反方向的事都没发生：

* 工具缺失时，阶段**不会**凭空产出结论——没有原生 ``status``、没有 ``stat.rpt``、
  没有 ``schematic.svg``，只有一条带理由的 NOT_INSTALLED；
* 结论无法被伪造——零字节报告、命令轨迹不符、未跑过的综合都会抛错；后端拒绝接受
  一份没有真实 Liberty 的综合报告；商业品牌的连接探测在类型层就写不出仿真通过。

对应的真实环境记录见 ``docs/p4-toolchain-probe-20261205.md``；本文件会把该记录里
标为 NOT_INSTALLED 的条目与本轮探测逐条比对，工具补齐而文档未更新时直接失败。
"""

from __future__ import annotations

import json
import os
import re
import shutil
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.errors import ConfigurationError, InvalidRequestError, ToolNotInstalledError
from app.models.enums import ArtifactKind, ToolStatus
from app.models.execution import ExecutionResult
from app.registry.models import (
    HealthRecord,
    RegistryCandidate,
    RejectionReason,
    RouteRequest,
    Stage,
    binding_from_decision,
)
from app.registry.resolver import resolve
from app.registry.seed import default_entries
from app.runtime.env import eda_prefix, with_eda_on_path
from app.runtime.process import ProcessExecutor
from app.runtime.whitelist import DEFAULT_COMMANDS
from app.security.scope import ResourceScope
from app.storage.artifact_store import ArtifactStore, sha256_of
from app.tools.eda.commercial import (
    COMMERCIAL_PRODUCTS,
    commercial_availability,
    probe_commercial_provider,
)
from app.tools.eda.job_advanced import ARTIFACTS as ADVANCED_ARTIFACTS
from app.tools.eda.job_advanced import assess_advanced
from app.tools.eda.openroad import BackendReport, OpenROADRunner, PDKConfig
from app.tools.eda.probe import PROBES, SBY_SOLVERS, probe_environment
from app.tools.eda.rtl_bundle import store_registered_bundle
from app.tools.eda.sby import TASKS, SbyRunner
from app.tools.eda.schematic import export_schematic
from app.tools.eda.tool_trace import ObservedToolCall, ToolTrace
from app.tools.eda.yosys import YosysRunner
from app.verification.provider_models import ProbeFailure
from app.verification.registry import get_design_profile
from app.workflow.v2.eda import pdk_config_from_env

REPO = Path(__file__).resolve().parents[2]
DESIGN = "fifo"
RUN_ID = "p4blocked"
PROBE_DOC = REPO / "docs" / "p4-toolchain-probe-20261205.md"

#: 私有归档必须落在仓库内（受管 scratch 直接子目录），与真实执行用例同一口径。
STORE_ROOT = REPO / "scratch" / "p4-blocked-store"

#: 这些阶段原生工具的 ``command_key`` 由部署白名单固定，assessor 逐字比对。
EXPECTED_COMMANDS = {
    "formal": (("yosys.version", "yosys.slang", "sby.version", "z3.version", "sby.task"), ("checked.sby",)),
    "synthesis": (("yosys.version", "yosys.synth"), ("-Q", "-T", "-l", "yosys.log", "-s", "synth.ys")),
    "netlist": (("netlistsvg.version", "netlistsvg.render"), ("-o", "schematic.svg", "netlist.json")),
}

#: 最小合法 write_json 网表：只是渲染器的**输入**，SVG 仍必须由真实 netlistsvg 产生。
MINIMAL_NETLIST = json.dumps({
    "modules": {"fifo": {
        "ports": {"clk": {"direction": "input", "bits": [2]}},
        "cells": {},
    }},
}).encode("utf-8")

pytestmark = [pytest.mark.integration]

#: 路由可以给出的合法阻塞理由（全是“没有证据”类）；健康未探测是本轮的真实成因。
BLOCKING_REASONS = frozenset({
    RejectionReason.HEALTH_UNKNOWN, RejectionReason.HEALTH, RejectionReason.ADAPTER_NOT_APPROVED,
    RejectionReason.FORMAL_TASK_UNREGISTERED, RejectionReason.STAGE_UNSUPPORTED,
    RejectionReason.DISABLED, RejectionReason.NOT_EXECUTABLE, RejectionReason.SCOPE,
})


def _command_executable(key: str) -> str:
    """取探测命令实际会调用的可执行名（netlistsvg 走 node）。

    不能用 ``whitelisted_executables()`` 反查：它是 ``executable -> key`` 的有损
    投影，yosys 的四个命令共用一个键，反查会丢条目。
    """

    for spec in DEFAULT_COMMANDS:
        if spec.key == key:
            return spec.executable
    raise AssertionError(f"探测命令 {key} 不在执行白名单里")


def _binary_present(name: str) -> bool:
    return (eda_prefix() / "bin" / name).is_file() or shutil.which(name) is not None


@pytest.fixture(scope="module")
def host():
    """真实探测一次并复用：探测会启动 version 命令，不必每个用例重付。"""

    shutil.rmtree(STORE_ROOT, ignore_errors=True)  # 只保留最近一次证据，不与历史混读
    store = ArtifactStore(STORE_ROOT)
    executor = ProcessExecutor(base_env=with_eda_on_path(os.environ), default_cwd=REPO)
    environment = probe_environment(executor)
    profile = get_design_profile(DESIGN, root=REPO, verification_package="enhanced-v1")
    bundle = store_registered_bundle(
        store, RUN_ID, root=REPO, top=profile.top, entry=profile.golden_rtl,
        sources=profile.golden_sources, parameters=profile.parameter_values,
    )
    return executor, store, environment, bundle


def test_probe_conclusion_matches_the_disk_and_the_recorded_note(host):
    """探测结论必须等于磁盘事实，并且没有漂移出 P4 记录文档。"""

    _, _, environment, _ = host
    assert environment.isolation == "none"
    # 探测只声明"看见了什么"，从不声明组合可用（红线 8：声明不等于证据）。
    assert environment.combination_verified is False
    for name, key in PROBES.items():
        item = environment.items[name]
        present = _binary_present(_command_executable(key))
        if not present:
            assert item.status == "NOT_INSTALLED", f"{name} 本机没有可执行文件却报 {item.status}"
        if item.status == "OK":
            assert present, f"{name} 报 OK 但 PATH 上找不到可执行文件"
    assert environment.items["slang"].status != "OK" or environment.items["yosys"].status == "OK"
    if all(environment.items[name].status != "OK" for name in SBY_SOLVERS):
        assert environment.solver is None, "一个求解器都没探测到，不能声称 solver 可用"
    if not (os.environ.get("PDK_ROOT") or "").strip():
        assert environment.items["pdk"].status != "OK"

    assert PROBE_DOC.is_file(), f"缺少环境记录文档：{PROBE_DOC}"
    # 工具列可能带注释（如 ``sby（SymbiYosys）``），只取首个标识。
    recorded = {
        name for name in re.findall(
            r"^\|\s*([A-Za-z0-9_]+)[^|]*\|\s*\*\*NOT_INSTALLED\*\*",
            PROBE_DOC.read_text(encoding="utf-8"), re.MULTILINE,
        )
    }
    assert {"yosys", "sby", "openroad"} <= recorded
    for name in recorded & set(PROBES):
        assert environment.items[name].status == "NOT_INSTALLED", (
            f"{PROBE_DOC.name} 记录 {name} 为 NOT_INSTALLED，本轮探测却不是；"
            "环境已变化，必须先重跑探测并追加真实输出，再解除对应门禁"
        )


def test_formal_gate_blocks_without_any_native_status(host):
    """SBY 缺失时只留下一条带理由的记录：没有 status、没有引擎日志、没有计数。"""

    executor, store, environment, _ = host
    report = SbyRunner(executor, store).run(
        "fifo_bmc", run_id=RUN_ID, environment=environment, untrusted=False,
    )
    assert report.isolation == "none"
    assert report.tasks == ("fifo_bmc",)
    mode, depth = TASKS["fifo_bmc"]
    # 固定任务不被改写：既不把 prove 降成 bmc，也不把 bmc 的 depth 悄悄加大。
    assert (report.mode, report.depth) == (mode, depth)
    assert report.signoff is False and report.simulation_pass is False
    stored = json.loads(store.read_bytes(report.environment_artifact))
    assert stored == environment.model_dump(mode="json")

    blockers = [environment.items[name].status for name in ("yosys", "sby", "slang", "z3")]
    if "NOT_INSTALLED" in blockers:
        assert report.tool_status is ToolStatus.NOT_INSTALLED
        assert report.status is None, "工具没跑，不能有任何证明结论"
        assert report.status_artifact is None and report.engine_log_artifacts == ()
        assert report.assertion_check_artifact is None and report.assertion_count is None
        assert report.cover_count is None and report.archive_files == 0
        assert report.reason and report.rtl is None
        assert report.execution_artifact is None, "未启动进程却留了执行回执"


def test_synthesis_gate_cannot_publish_metrics_it_never_measured(host):
    """综合没跑成时，cells/area 必须为空且不得归档任何 stat/netlist 产物。"""

    executor, store, environment, bundle = host
    report = YosysRunner(executor, store).run(
        top=bundle.top, bundle=bundle, untrusted=False, verification_package="enhanced-v1",
    )
    assert report.status in {"OK", "NOT_INSTALLED", "UNSUPPORTED", "ERROR", "TIMEOUT"}
    # 演示级口径写死在模型里：综合永远不给签核、也不给仿真结论。
    assert report.signoff is False and report.simulation_pass is False
    assert report.bundle_digest == bundle.digest
    assert {"environment", "script", "bundle_manifest"} <= set(report.artifacts)
    for ref in report.artifacts.values():
        store.verify(ref)
    assert json.loads(store.read_bytes(report.artifacts["environment"]))["status"] in {
        "OK", "NOT_INSTALLED", "UNSUPPORTED",
    }
    if environment.items["yosys"].status != "OK":
        assert report.status == "NOT_INSTALLED"
        assert report.cells is None and report.area is None and report.cell_types == {}
        assert not ({"stat.rpt", "netlist.v", "netlist.json", "yosys.log"} & set(report.artifacts)), (
            "工具没跑却归档了原生报告，等于凭空造证据"
        )
        assert report.reason


def test_netlist_render_gate_refuses_an_svg_without_the_renderer(host):
    """渲染器缺失时度量仍来自真实 JSON，但一张 SVG 都不许出现。"""

    executor, store, environment, _ = host
    netlist = store.put_bytes(
        run_id=RUN_ID, name="netlist_json", filename="netlist.json",
        kind=ArtifactKind.BACKEND, data=MINIMAL_NETLIST,
    )
    report = export_schematic(executor, store, netlist=netlist, untrusted=False)
    assert (report.cells, report.connection_bits) == (0, 1)
    assert report.status in {"OK", "NOT_INSTALLED", "UNSUPPORTED", "ERROR", "TIMEOUT", "TOO_LARGE"}
    if environment.items["netlistsvg"].status != "OK":
        assert report.status == "NOT_INSTALLED"
        assert "svg" not in report.artifacts, "没渲染成功却能读出 SVG 产物"
        assert report.reason
        assert report.artifacts["netlist"].checksum == sha256_of(MINIMAL_NETLIST)


def test_backend_gate_refuses_a_synthesis_that_never_ran(host):
    """后端只接受带真实 Liberty 的综合报告；签核字段在模型层就写不出来。"""

    executor, store, _, bundle = host
    synthesis = YosysRunner(executor, store).run(
        top=bundle.top, bundle=bundle, untrusted=False, verification_package="enhanced-v1",
    )
    pdk = PDKConfig(
        pdk="nangate45", liberty="libs/ref/liberty/sky130.lib",
        tech_lef="libs/ref/tech/sky130.tlef",
        cell_lefs=("libs/ref/std_cell/merged.lef",), gds=("libs/ref/gds/sky130.gds",),
        layer_map="vars/cell.gds.layer_map", site="unithd", clock_buffer="BUFHEX",
        clock_buffers=("BUFHEX", "CLKBUFHEX"), signal_layers="met1-met5",
        clock_layers="met3-met5", pin_h_layer="met3", pin_v_layer="met2",
        signal_rc_layer="met3", clock_rc_layer="met4", power_net="VDD", ground_net="VSS",
        power_pin="VDD", ground_pin="VSS",
    )
    if synthesis.status != "OK":
        # 级联门禁：综合没拿到真实 Liberty 映射时，后端连工作区都不该创建。
        with pytest.raises(ConfigurationError, match="综合"):
            OpenROADRunner(executor, store).run(synthesis=synthesis, pdk=pdk, untrusted=False)

    # PDK 只能来自服务端登记文件；未登记即 NOT_INSTALLED，不去猜目录布局。
    unconfigured = {key: value for key, value in os.environ.items() if key != "CDA_V2_PDK_CONFIG"}
    with pytest.raises(ToolNotInstalledError):
        pdk_config_from_env(unconfigured, REPO, "nangate45")

    with pytest.raises(ValidationError):
        BackendReport(status="OK", run_id=RUN_ID, isolation="none", signoff=True)
    with pytest.raises(ValidationError):
        BackendReport(status="OK", run_id=RUN_ID, isolation="none", simulation_pass=True)


def test_scale_gate_refuses_to_render_an_oversized_netlist(host):
    """超出登记规模先拒渲染，而不是裁一半再报成功。"""

    executor, store, _, _ = host
    cells = {f"c{index}": {"type": "$dff", "connections": {"\\D": [index]}} for index in range(600)}
    huge = store.put_bytes(
        run_id=RUN_ID, name="huge_netlist", filename="netlist.json",
        kind=ArtifactKind.BACKEND,
        data=json.dumps({"modules": {"fifo": {"ports": {}, "cells": cells}}}).encode("utf-8"),
    )
    oversized = export_schematic(executor, store, netlist=huge, max_cells=500, untrusted=False)
    assert oversized.status == "TOO_LARGE"
    assert oversized.cells == 600 and "svg" not in oversized.artifacts


def test_native_assessor_refuses_reports_it_did_not_produce():
    """证据 parser 是最后一道闸：轨迹不符或零字节报告都不能变成判读。"""

    now = datetime.now(UTC)

    def call(key: str, argv: tuple[str, ...]) -> ObservedToolCall:
        return ObservedToolCall(
            started_at=now, finished_at=now,
            execution=ExecutionResult(
                command_key=key, argv=("/usr/bin/true", *argv), exit_code=0,
                stdout="ok 1.0", duration_s=0.01,
            ),
        )

    for kind in ("formal", "synthesis", "netlist"):
        keys, tail = EXPECTED_COMMANDS[kind]
        # 用别的工具的轨迹冒充：命令序列第一眼就不对。
        impostor = ToolTrace(calls=tuple(call("verilator.version", ("--version",)) for _ in keys))
        with pytest.raises(ValueError, match="工具轨迹"):
            assess_advanced(kind, top=DESIGN, raw={}, trace=impostor, execution=impostor.calls[-1].execution)
        # 轨迹对了但报告是空的：0 字节不算证据，超限也不算。
        steps = tuple(call(key, ()) for key in keys[:-1]) + (call(keys[-1], tail),)
        trace = ToolTrace(calls=steps)
        names = {name for name, _, _, _ in ADVANCED_ARTIFACTS[kind]}
        with pytest.raises(ValueError, match="原生产物"):
            assess_advanced(kind, top=DESIGN, raw={name: b"" for name in names},
                            trace=trace, execution=steps[-1].execution)


def test_commercial_simulators_grant_nothing_without_a_bridge():
    """商业品牌：本机三层检查都如实缺失，连接探测拿不到任何能力。"""

    for vendor, product in COMMERCIAL_PRODUCTS.items():
        installed = [name for name in product.binaries if _binary_present(name)]
        availability = commercial_availability(vendor)
        findings = probe_commercial_provider(vendor)
        assert availability.installed == bool(installed)
        if not installed:
            assert availability.failure is ProbeFailure.NOT_INSTALLED
            assert availability.found == () and availability.whitelisted_keys == ()
        assert availability.executable_locally == (
            availability.installed and bool(availability.whitelisted_keys)
        )
        # transport=local：没有网络、没有执行，因此不可能有工具发现与仿真结论。
        assert findings.transport == "local"
        assert findings.ran_simulation is False
        assert findings.grants_capabilities is False
        assert findings.tools == ()
        assert findings.failure is not None


def test_registry_route_stays_blocked_for_unprobed_formal_tools():
    """声明式登记 + 未探测健康 ⇒ 路由必须阻塞且不得生成运行绑定。"""

    scope = ResourceScope.tenant_scope("p4-blocked")
    pairs = default_entries(tenant="p4-blocked")
    candidates = [
        RegistryCandidate(entry=entry, revision=revision,
                          health=HealthRecord.unknown(entry.entry_id, revision.revision))
        for entry, revision in pairs
    ]
    formal = [item for item in candidates if item.revision.capability(Stage.FORMAL) is not None]
    assert formal, "种子登记里没有 formal 能力，本用例失去意义"

    decision = resolve(candidates, RouteRequest(
        scope=scope, stage=Stage.FORMAL, formal_task_id="fifo_enhanced_safety",
    ))
    assert decision.selected is None and decision.blocked is True
    reasons = {item.reason for item in decision.rejections}
    assert decision.rejections and all(item.detail for item in decision.rejections)
    # 每个 formal 候选都要被点名淘汰，静默丢弃等于没有门禁。
    rejected_ids = {item.entry_id for item in decision.rejections}
    assert {item.entry_id for item in formal} <= rejected_ids
    assert reasons <= BLOCKING_REASONS
    assert RejectionReason.NOT_SELECTED not in reasons
    # 阻塞的真因只能是“健康没证据”或“组合未批准”，而不是路径被意外搜到。
    assert reasons & {RejectionReason.HEALTH_UNKNOWN, RejectionReason.ADAPTER_NOT_APPROVED}

    with pytest.raises(InvalidRequestError, match="没有选中工具"):
        binding_from_decision(
            decision, binding_id="0" * 32, scope=scope, run_id=RUN_ID, created_by="test",
        )
