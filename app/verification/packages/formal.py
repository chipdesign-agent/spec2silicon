"""增强包登记的形式任务清单与固定输入模板；登记不是工具或证明结论。"""
from __future__ import annotations

import re
from typing import Literal, Self

from pydantic import Field, model_validator

from app.errors import ConfigurationError
from app.models.workflow_contracts import DesignId, FrozenModel, Identifier, RelativeFile, stable_digest
from app.verification.packages.catalog import enhanced_tasks, formal_depth, select_parameters


class FormalProperty(FrozenModel):
    name: Identifier
    kind: Literal["assert", "cover"]
    scope: str = Field(min_length=1)


class RegisteredFormalTask(FrozenModel):
    schema_version: Literal[1] = 1
    id: Identifier
    purpose: Literal["prove_safety", "bmc_integrity_progress", "cover_reachability"]
    design: DesignId
    verification_package: Literal["enhanced-v1"] = "enhanced-v1"
    parameters: dict[str, int]
    mode: Literal["prove", "bmc", "cover"]
    depth: int = Field(gt=0, strict=True)
    engine: Literal["smtbmc z3"] = "smtbmc z3"
    source: RelativeFile
    template: RelativeFile = "app/verification/packages/enhanced.sby"
    top: Identifier
    clocks: tuple[Identifier, ...]
    assumptions: tuple[str, ...]
    properties: tuple[FormalProperty, ...] = Field(min_length=1)
    structure_dependencies: tuple[str, ...] = ()
    signoff: Literal[False] = False
    simulation_pass: Literal[False] = False

    @model_validator(mode="after")
    def registered_identity(self) -> Self:
        if self.parameters != select_parameters(self.design, "enhanced-v1", self.parameters):
            raise ValueError("形式参数必须属于登记配置")
        if len({item.name for item in self.properties}) != len(self.properties):
            raise ValueError("形式属性库存不能重复")
        if self.mode == "cover" and not any(item.kind == "cover" for item in self.properties):
            raise ValueError("cover 必须有独立登记覆盖点")
        return self

    @property
    def digest(self) -> str:
        return stable_digest(self.model_dump(mode="json"))


# 有界任务只检查列出的性质，不把它描述为完整协议证明。
_SAFETY = {
    "fifo": (("reset_outputs", "复位后的空满与输出"), ("occupancy_flags", "独立占用计数与空满标志"),
             ("output_hold", "拒绝读时输出保持")),
    "async_fifo": (("write_capacity", "已接受写不能越过容量"), ("read_available", "已接受读不能越过数据"),
                   ("reset_outputs", "共同复位后的输出和空标志")),
    "apb": (("response_phase", "响应只在完成阶段"), ("reset_outputs", "复位后无完成响应")),
    "axi_lite": (("b_hold", "写响应反压时保持"), ("r_hold", "读响应反压时保持"),
                 ("reset_outputs", "复位后无有效响应")),
    "uart": (("reset_outputs", "复位后发送空闲且无接收脉冲"), ("rx_pulse", "接收有效脉冲单周期")),
    "spi": (("idle_outputs", "空闲时 CS/SCLK"), ("reset_outputs", "复位后空闲"),
            ("done_pulse", "完成脉冲单周期")),
}
_INTEGRITY = {
    "fifo": (("data_integrity", "独立队列 ghost 的逐项数据一致性"),),
    "async_fifo": (("data_integrity", "共同复位恢复后独立队列 ghost 的有界数据一致性"),),
    "apb": (("register_integrity", "独立 CTRL/DATA/IRQ、strobes、置位优先及非法读响应"),),
    "axi_lite": (("write_progress", "独立 AW/W 接受后有界产生写响应"),
                 ("read_progress", "独立 AR 接受后有界产生读响应"),
                 ("data_integrity", "独立寄存器 ghost、strobes、响应及同沿读写的写前值")),
    "uart": (("tx_progress", "已接受发送帧在实际 BIT_CYCLES 参数下有界完成"),
             ("data_integrity", "独立 TX 帧 ghost 的 LSB/奇偶/停止位/数据配置锁存与完整位周期")),
    "spi": (("transaction_progress", "clk_div<=16 假设下接受事务有界完成"),
            ("data_integrity", "独立 mode0 ghost 的边沿/数据/配置锁存及完整接收字节")),
}
_COVER = {
    "fifo": (("reach_full", "到达满"), ("reach_read", "完成已接受读")),
    "async_fifo": (("reach_write", "恢复后已接受写"), ("reach_read", "恢复后已接受读")),
    "apb": (("reach_completion", "合法访问完成"),),
    "axi_lite": (("reach_b", "写响应被接受"), ("reach_r", "读响应被接受")),
    "uart": (("reach_tx_completion", "完整发送结束"), ("reach_rx", "接收有效帧")),
    "spi": (("reach_completion", "完整事务结束"),),
}
_CLOCKS = {"fifo": ("clk",), "async_fifo": ("wclk", "rclk"), "apb": ("PCLK",),
           "axi_lite": ("ACLK",), "uart": ("clk",), "spi": ("clk",)}


def registered_formal_tasks(design: str, parameters: dict[str, int]) -> tuple[RegisteredFormalTask, ...]:
    selected = select_parameters(design, "enhanced-v1", parameters)
    tasks = []
    for index, (purpose, mode) in enumerate(zip(
        ("prove_safety", "bmc_integrity_progress", "cover_reachability"), ("prove", "bmc", "cover"), strict=False,
    )):
        assumptions = ["初始采样必须断言登记复位；数字模型不证明模拟或物理安全"]
        if design == "async_fifo":
            assumptions += ["共同初始断言 wrst/rrst，允许错开释放；本任务不允许单域重新断言复位",
                            "多时钟全局离散推进，每步至多一个域上升沿，两域各至多8步有上升沿",
                            "共同复位断言时至少各域一次上升沿；恢复前不接受操作"]
        if design == "apb":
            assumptions += ["access 等待且未撤销 PSEL 时保持控制/地址/写数据/strobes 稳定"]
        if design == "axi_lite":
            assumptions += ["AW/W/AR VALID 等待 READY 时保持 VALID 与各通道 payload 稳定"]
        if design == "axi_lite" and mode != "prove":
            assumptions += ["BVALID/RVALID 待接受时 BREADY/RREADY 至多8周期响应"]
        if design == "spi" and mode != "prove":
            assumptions += ["本任务接受 start 时 clk_div<=16；其他分频值不在有界结论内"]
        properties = [FormalProperty(name=name, kind="assert", scope=scope) for name, scope in _SAFETY[design]]
        if mode == "bmc":
            properties += [FormalProperty(name=name, kind="assert", scope=scope) for name, scope in _INTEGRITY[design]]
        if mode == "cover":
            properties += [FormalProperty(name=name, kind="cover", scope=scope) for name, scope in _COVER[design]]
        tasks.append(RegisteredFormalTask(
            id=enhanced_tasks(design)[index], purpose=purpose, design=design, parameters=selected,
            mode=mode, depth=64 if mode == "prove" else formal_depth(design, selected),
            source=f"examples/{design}/verification_packages/enhanced_v1/formal/{design}_sva.sv",
            top=f"{design}_formal", clocks=_CLOCKS[design], assumptions=tuple(assumptions),
            properties=tuple(properties),
        ))
    return tuple(tasks)


def property_source(source: str, task: RegisteredFormalTask) -> str:
    """仅处理登记资产的固定段落；保留行号，不预处理候选源码或放宽属性。"""
    result = []
    section = None
    seen: set[str] = set()
    for line in source.splitlines(keepends=True):
        marker = re.fullmatch(r"//% (BEGIN|END) (INTEGRITY|COVER|BOUNDED)\s*", line)
        if marker:
            action, name = marker.groups()
            if action == "BEGIN":
                if section is not None or name in seen:
                    raise ConfigurationError("形式资产的固定段落重复或嵌套")
                section = name
                seen.add(name)
            elif section != name:
                raise ConfigurationError("形式资产段落不配对")
            else:
                section = None
            result.append("\n")
            continue
        enabled = section is None or (section == "INTEGRITY" and task.mode == "bmc") or (
            section == "COVER" and task.mode == "cover") or (section == "BOUNDED" and task.mode != "prove")
        result.append(line if enabled else "\n")
    if section is not None:
        raise ConfigurationError("形式资产段落未闭合")
    compiled = "".join(result)
    labels = tuple((match.group(1), match.group(2)) for match in re.finditer(
        r"\b([A-Za-z_]\w*)\s*:\s*(assert|cover)\b", compiled))
    if set(labels) != {(item.name, item.kind) for item in task.properties} or len(labels) != len(task.properties):
        raise ConfigurationError("登记 manifest 与形式源码属性库存不一致")
    return compiled


def render_registered_task(template: str, task: RegisteredFormalTask, *, sources: tuple[str, ...],
                           files: tuple[str, ...], include_dirs: tuple[str, ...]) -> str:
    # 路径来自已校验并保持原目录的 materialize_bundle；无客户端自由 flags/脚本。
    parameters = " ".join(f"-G{key}={value}" for key, value in sorted(task.parameters.items()))
    includes = " ".join(f"-I{path}" for path in include_dirs)
    read = (
        f"read_slang --top {task.top} -D FORMAL {parameters} {includes} "
        + " ".join((*sources, f"{task.design}_sva.sv"))
    )
    expected = (
        "[options]\nmode {mode}\ndepth {depth}\nmulticlock {multiclock}\n\n"
        "[engines]\nsmtbmc z3\n\n[script]\n{read}\n"
        "write_rtlil assertion_inventory.il\nprep -top {top}\n\n[files]\n{files}\n"
    )
    if template != expected:
        raise ConfigurationError("增强 SBY 固定模板已改变，需显式重新登记")
    return template.format(mode=task.mode, depth=task.depth, multiclock="on" if task.design == "async_fifo" else "off",
                           read=read, top=task.top, files="\n".join((*files, f"{task.design}_sva.sv")))
