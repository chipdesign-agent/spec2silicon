"""登记的数字网表结构核对；不运行工具、不猜测拓扑，也不是 CDC/RDC 签核。"""
from __future__ import annotations

import json
from typing import Literal, Self

from pydantic import model_validator

from app.errors import ChipDesignError
from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind
from app.models.execution import ExecutionResult
from app.models.workflow_contracts import DesignId, FrozenModel, Sha256, stable_digest
from app.storage.artifact_store import ArtifactStore
from app.verification.packages.catalog import select_parameters


class StructureCheck(FrozenModel):
    id: str
    scope: str
    matched: bool
    reason_code: str | None = None


class CdcRdcEvidence(FrozenModel):
    schema_version: Literal[1] = 1
    status: Literal["not_run", "UNSUPPORTED", "CHECKED", "FAILED"]
    design: DesignId
    verification_package: str
    bundle_digest: Sha256 | None = None
    parameters: dict[str, int]
    adapter: str | None = None
    adapter_digest: Sha256 | None = None
    netlist: ArtifactRef | None = None
    execution: ArtifactRef | None = None
    synthesis_report: ArtifactRef | None = None
    report: ArtifactRef | None = None
    checks: tuple[StructureCheck, ...] = ()
    domains: tuple[str, ...] = ()
    reason_code: str | None = None
    signoff: Literal[False] = False
    simulation_pass: Literal[False] = False
    limitations: tuple[str, ...] = (
        "仅登记适配器的同步器级联、源/目标时钟与复位连接结构核对，不检查全部跨域路径",
        "数字仿真、端口 ghost、Gray 不变量及本结构报告均不证明亚稳态或物理实现安全",
        "不检查恢复/去除时间、复位释放模拟效应、MTBF、布局布线或时序签核",
        "共同复位恢复后的数据语义不适用于单域复位后的旧数据",
    )

    @model_validator(mode="after")
    def actual_structure(self) -> Self:
        if self.status in {"CHECKED", "FAILED"}:
            if (self.netlist is None or self.execution is None or self.synthesis_report is None
                    or self.bundle_digest is None or self.adapter != ASYNC_ADAPTER["id"]
                    or self.adapter_digest != stable_digest(ASYNC_ADAPTER)
                    or tuple(item.id for item in self.checks) != tuple(item["id"] for item in ASYNC_ADAPTER["chains"])
                    or self.design != "async_fifo" or self.verification_package != "enhanced-v1"):
                raise ValueError("结构结论必须有实际工具网表、执行和登记适配器")
            select_parameters(self.design, self.verification_package, self.parameters)
            if self.netlist.kind != ArtifactKind.BACKEND or self.execution.kind != ArtifactKind.REPORT:
                raise ValueError("结构报告只能核对真实综合网表和原生执行")
            if self.synthesis_report.kind != ArtifactKind.REPORT:
                raise ValueError("结构报告必须绑定归档综合报告")
            if (self.status == "CHECKED") != all(item.matched for item in self.checks):
                raise ValueError("结构状态必须与完整检查一致")
        elif self.checks:
            raise ValueError("不支持或未执行不能填入结构检查成功")
        return self


# 名称只用于定位已登记信号；结论来自单元类型、D/Q/CLK/ARST 的实际连接。
ASYNC_ADAPTER = {
    "id": "enhanced_async_fifo_sync_v1", "top": "async_fifo", "clock_edge": 1, "reset_active": 1,
    "chains": (
        {"id": "read_to_write", "source": "read_gray", "stage1": "read_sync1", "stage2": "read_sync2",
         "source_clock": "rclk", "source_reset": "rrst", "clock": "wclk", "reset": "wrst"},
        {"id": "write_to_read", "source": "write_gray", "stage1": "write_sync1", "stage2": "write_sync2",
         "source_clock": "wclk", "source_reset": "wrst", "clock": "rclk", "reset": "rrst"},
    ),
}


def _integer(value: object) -> int:
    if isinstance(value, str) and value and set(value) <= {"0", "1"}:
        return int(value, 2)
    if type(value) is int:
        return value
    raise ValueError("网表参数不是已知常量")


def _register(cell: dict) -> tuple[list, list, list, list, bool]:
    connections, parameters, kind = cell.get("connections", {}), cell.get("parameters", {}), cell.get("type")
    if kind in {"$adff", "$adffe"}:
        enabled = kind == "$adff" or (connections.get("EN") == ["1"] and _integer(parameters.get("EN_POLARITY")) == 1)
        correct = (_integer(parameters.get("CLK_POLARITY")) == 1
                   and _integer(parameters.get("ARST_POLARITY")) == 1
                   and _integer(parameters.get("ARST_VALUE")) == 0
                   and enabled)
        return connections["D"], connections["Q"], connections["CLK"], connections["ARST"], correct
    if kind in {"$_DFF_PP0_", "$_DFFE_PP0P_"}:
        enabled = kind == "$_DFF_PP0_" or connections.get("E") == ["1"]
        return connections["D"], connections["Q"], connections["C"], connections["R"], enabled
    raise ValueError("结构适配器未登记该顺序单元类型")


def _chain_register(module: dict, *, source: list, target: list, clock: list, reset: list) -> bool:
    driven: set = set()
    correct = True
    for cell in module.get("cells", {}).values():
        connections = cell.get("connections", {})
        directions = cell.get("port_directions", {})
        outputs = [bit for port, direction in directions.items() if direction == "output"
                   for bit in connections.get(port, [])]
        if not directions:
            raise ValueError("网表单元缺少真实端口方向")
        if not set(outputs) & set(target):
            continue
        data, outputs, actual_clock, actual_reset, polarities = _register(cell)
        if len(data) != len(outputs) or not set(outputs) <= set(target):
            return False
        for incoming, outgoing in zip(data, outputs, strict=False):
            if outgoing in driven or incoming != source[target.index(outgoing)]:
                correct = False
            driven.add(outgoing)
        correct = correct and actual_clock == clock and actual_reset == reset and polarities
    return correct and driven == set(target)


def check_cdc_rdc(store: ArtifactStore, *, run_id: str, design: DesignId, verification_package: str,
                  parameters: dict[str, int], bundle_digest: str | None, netlist: ArtifactRef | None,
                  execution: ArtifactRef | None, synthesis_report: ArtifactRef | None = None) -> CdcRdcEvidence:
    common = dict(design=design, verification_package=verification_package, parameters=parameters,
                  bundle_digest=bundle_digest, netlist=netlist, execution=execution, synthesis_report=synthesis_report)
    status, reason = "not_run", "CDC_NETLIST_NOT_RUN"
    checks: list[StructureCheck] = []
    adapter = None
    if design != "async_fifo" or verification_package != "enhanced-v1":
        status, reason = "UNSUPPORTED", "CDC_ADAPTER_UNREGISTERED"
    elif netlist is not None and execution is not None and synthesis_report is not None and bundle_digest is not None:
        adapter = ASYNC_ADAPTER
        try:
            select_parameters(design, verification_package, parameters)
            if (netlist.kind != ArtifactKind.BACKEND or execution.kind != ArtifactKind.REPORT
                    or synthesis_report.kind != ArtifactKind.REPORT
                    or netlist.run_id != execution.run_id or netlist.size_bytes > 32 * 1024 * 1024
                    or execution.size_bytes > 8 * 1024 * 1024 or synthesis_report.size_bytes > 8 * 1024 * 1024):
                raise ValueError("网表来源不属于该工具执行或超过预算")
            synthesis = json.loads(store.read_bytes(synthesis_report))
            if (synthesis.get("status") != "OK" or synthesis.get("top") != design
                    or synthesis.get("verification_package") != verification_package
                    or synthesis.get("parameters") != parameters or synthesis.get("bundle_digest") != bundle_digest
                    or synthesis.get("artifacts", {}).get("netlist.json") != netlist.model_dump(mode="json")
                    or synthesis.get("artifacts", {}).get("execution") != execution.model_dump(mode="json")):
                raise ValueError("实际综合报告、网表及工程身份不一致")
            actual = ExecutionResult.model_validate_json(store.read_bytes(execution))
            if actual.command_key not in {"yosys.synth", "yowasp.synth"} or actual.timed_out or actual.exit_code != 0:
                raise ValueError("网表缺少成功的固定 Yosys 执行")
            module = json.loads(store.read_bytes(netlist))["modules"]["async_fifo"]
            width = parameters["DEPTH"].bit_length()
            ports = module["ports"]
            names = module["netnames"]
            domain_bits = [ports[name]["bits"] for name in ("wclk", "rclk", "wrst", "rrst")]
            if (any(len(bits) != 1 or type(bits[0]) is not int for bits in domain_bits)
                    or len({bits[0] for bits in domain_bits}) != 4
                    or any(ports[name]["direction"] != "input" for name in ("wclk", "rclk", "wrst", "rrst"))):
                raise ValueError("域和复位端口结构不支持")
            for chain in adapter["chains"]:
                source, first, second = (names[chain[key]]["bits"] for key in ("source", "stage1", "stage2"))
                if (
                    not len(source) == len(first) == len(second) == width
                    or not all(type(bit) is int for bit in (*source, *first, *second))
                ):
                    raise ValueError("登记同步器宽度或信号映射不支持")
                clock, reset = ports[chain["clock"]]["bits"], ports[chain["reset"]]["bits"]
                if len(clock) != 1 or len(reset) != 1 or clock == reset:
                    raise ValueError("时钟/复位映射不支持")
                # 源 Gray 必须来自对侧域寄存器；不把名称本身当作结构成功。
                source_clock, source_reset = ports[chain["source_clock"]]["bits"], ports[chain["source_reset"]]["bits"]
                source_drivers = [cell for cell in module["cells"].values()
                                  if set(cell.get("connections", {}).get("Q", [])) & set(source)]
                if not source_drivers:
                    raise ValueError("Gray 源寄存器结构不支持")
                source_outputs = [bit for cell in source_drivers for bit in cell["connections"]["Q"] if bit in source]
                origin = (len(source_outputs) == len(source) and set(source_outputs) == set(source)
                          and all(_register(cell)[2:4] == (source_clock, source_reset) and _register(cell)[4]
                                  for cell in source_drivers)
                          and len(set((*source, *first, *second))) == 3*width)
                first_ok = _chain_register(module, source=source, target=first, clock=clock, reset=reset)
                second_ok = _chain_register(module, source=first, target=second, clock=clock, reset=reset)
                checks.append(StructureCheck(id=chain["id"], scope="源 Gray 域及两级同步器时钟/复位/D/Q 连接",
                                             matched=origin and first_ok and second_ok,
                                             reason_code=(
                                                 None if origin and first_ok and second_ok
                                                 else "CDC_CONNECTION_MISMATCH"
                                             )))
            status = "CHECKED" if all(item.matched for item in checks) else "FAILED"
            reason = None if status == "CHECKED" else "CDC_CONNECTION_MISMATCH"
        except (ChipDesignError, OSError, UnicodeError, ValueError, KeyError, TypeError, AttributeError):
            checks = []
            status, reason = "UNSUPPORTED", "CDC_STRUCTURE_UNSUPPORTED"
    evidence = CdcRdcEvidence(**common, status=status, reason_code=reason, checks=tuple(checks),
        adapter=None if adapter is None else adapter["id"],
        adapter_digest=None if adapter is None else stable_digest(adapter),
        domains=("write:wclk/wrst", "read:rclk/rrst") if design == "async_fifo" else ())
    payload = evidence.model_dump(mode="json")
    ref = store.put_json(run_id=run_id, name=f"{design}_v2_cdc_rdc", payload=payload,
                         kind=ArtifactKind.REPORT, filename="cdc_rdc_report.json")
    return evidence.model_copy(update={"report": ref})
