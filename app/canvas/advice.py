"""画布 AI 建议：基于用户手画的模块图 + 已登记规格，给出**建议**。

边界（与红线 1/8/9 对齐）：

* 建议只是模型输出，**不是**仿真、lint、形式证明或签核结论；响应里固定写明；
* 输入端是用户画布（模块 / 端口 / 连线），不是 elaboration/netlist；服务端只做
  "图上可判定"的整理（未驱动输入、位宽不匹配、连到不存在端点的线被忽略并计数），
  这些整理本身不构成判定；
* 规格取注册表里的只读副本（服务端加载），不接受客户端塞入自己的 SPEC；
* 未配置 LLM 时直接抛 :class:`~app.errors.LLMUnavailableError`（HTTP 503），
  不返回"看起来像建议"的占位文本。
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.agent.llm import StructuredLLM, generate_structured
from app.agent.llm_factory import build_llm
from app.agent.prompt_guard import guard_untrusted, neutralize
from app.models.workflow_contracts import DesignId
from app.verification.registry import get_design_profile, load_registered_spec

MAX_MODULES = 64
MAX_PORTS_PER_MODULE = 24
MAX_NETS = 256
MAX_QUESTION_CHARS = 2000
MIN_QUESTION_CHARS = 3
MAX_ITEMS = 8
MAX_CONTEXT_CHARS = 6000

DISCLAIMER = (
    "Model advice about the user's block diagram only. It is not a simulation, "
    "lint, formal proof, coverage or sign-off result."
)


class AdviceModel(BaseModel):
    """建议接口的契约模型：与 v2 其它模型一样拒绝未知字段。"""

    model_config = ConfigDict(extra="forbid")


class AdvicePort(AdviceModel):
    id: str = Field(min_length=1, max_length=16)
    name: str = Field(min_length=1, max_length=40)
    direction: Literal["input", "output"]
    width: int = Field(ge=1, le=1024)


class AdviceModule(AdviceModel):
    id: str = Field(min_length=1, max_length=16)
    name: str = Field(min_length=1, max_length=40)
    kind: Literal["io", "register", "counter", "mux", "alu", "logic", "fifo", "memory"]
    width: int = Field(ge=1, le=1024)
    depth: int | None = Field(default=None, ge=1, le=65536)
    ports: tuple[AdvicePort, ...] = Field(min_length=1, max_length=MAX_PORTS_PER_MODULE)

    @model_validator(mode="after")
    def _unique_ports(self) -> AdviceModule:
        ids = [port.id for port in self.ports]
        if len(ids) != len(set(ids)):
            raise ValueError("端口 id 在同一模块内必须唯一")
        return self


class AdviceNet(AdviceModel):
    from_module: str = Field(min_length=1, max_length=16)
    from_port: str = Field(min_length=1, max_length=16)
    to_module: str = Field(min_length=1, max_length=16)
    to_port: str = Field(min_length=1, max_length=16)


class CanvasAdviceRequest(AdviceModel):
    """一次画布提问：完整图 + 焦点模块；图是用户画的权威结构。"""

    design: DesignId
    focus_module_id: str = Field(min_length=1, max_length=16)
    question: str = Field(min_length=MIN_QUESTION_CHARS, max_length=MAX_QUESTION_CHARS)
    modules: tuple[AdviceModule, ...] = Field(min_length=1, max_length=MAX_MODULES)
    nets: tuple[AdviceNet, ...] = Field(default=(), max_length=MAX_NETS)

    @model_validator(mode="after")
    def _known_focus(self) -> CanvasAdviceRequest:
        ids = [module.id for module in self.modules]
        if len(ids) != len(set(ids)):
            raise ValueError("模块 id 必须唯一")
        if self.focus_module_id not in ids:
            raise ValueError("focus_module_id 不在 modules 中")
        return self


class AdviceItem(AdviceModel):
    title: str = Field(min_length=3, max_length=120)
    detail: str = Field(min_length=3, max_length=800)
    severity: Literal["info", "warning", "error"]
    basis: Literal["ports", "wiring", "specification", "general"]


class CanvasAdviceContext(AdviceModel):
    design: DesignId
    focus_module: str
    focus_kind: str
    specification_version: int
    specification_digest: str
    neighbours: int
    ignored_nets: int
    undriven_inputs: tuple[str, ...]
    width_mismatches: tuple[str, ...]


class CanvasAdviceView(AdviceModel):
    summary: str = Field(min_length=3, max_length=800)
    items: tuple[AdviceItem, ...] = Field(min_length=1, max_length=MAX_ITEMS)
    generated: Literal[True] = True
    provenance: str
    model: str | None = None
    mode: str
    context: CanvasAdviceContext
    disclaimer: str = DISCLAIMER


class AdviceDraft(AdviceModel):
    """模型必须原样返回的 JSON 形状（比响应少来源与上下文）。"""

    summary: str = Field(min_length=3, max_length=800)
    items: tuple[AdviceItem, ...] = Field(min_length=1, max_length=MAX_ITEMS)


def _endpoint(
    modules: Mapping[str, AdviceModule], module_id: str, port_id: str
) -> tuple[AdviceModule, AdvicePort] | None:
    module = modules.get(module_id)
    if module is None:
        return None
    for port in module.ports:
        if port.id == port_id:
            return module, port
    return None


def _connected_nets(
    request: CanvasAdviceRequest, modules: Mapping[str, AdviceModule]
) -> tuple[list[str], int]:
    """只要一端是焦点模块的线；端点不存在的一律忽略并计数（不猜）。"""
    lines: list[str] = []
    ignored = 0
    focus = request.focus_module_id
    for net in request.nets:
        source = _endpoint(modules, net.from_module, net.from_port)
        target = _endpoint(modules, net.to_module, net.to_port)
        if source is None or target is None:
            ignored += 1
            continue
        if focus not in (net.from_module, net.to_module):
            continue
        lines.append(
            f"- {neutralize(source[0].name)}.{neutralize(source[1].name)}"
            f"[{source[1].width}] -> {neutralize(target[0].name)}.{neutralize(target[1].name)}"
            f"[{target[1].width}]"
            + ("" if source[1].width == target[1].width else " (width mismatch)")
        )
    return lines, ignored


def _focus_facts(
    request: CanvasAdviceRequest, modules: Mapping[str, AdviceModule]
) -> tuple[AdviceModule, list[str], list[str], int]:
    focus = modules[request.focus_module_id]
    driven: set[str] = set()
    mismatches: list[str] = []
    neighbours: set[str] = set()
    for net in request.nets:
        source = _endpoint(modules, net.from_module, net.from_port)
        target = _endpoint(modules, net.to_module, net.to_port)
        if source is None or target is None:
            continue
        if net.to_module == focus.id:
            driven.add(net.to_port)
        if net.from_module == focus.id or net.to_module == focus.id:
            neighbours.add(net.from_module if net.to_module == focus.id else net.to_module)
            if source[1].width != target[1].width:
                mismatches.append(
                    f"{source[0].name}.{source[1].name}[{source[1].width}] -> "
                    f"{target[0].name}.{target[1].name}[{target[1].width}]"
                )
    neighbours.discard(focus.id)
    undriven = [
        f"{focus.name}.{port.name}[{port.width}]"
        for port in focus.ports
        if port.direction == "input" and port.id not in driven
    ]
    return focus, undriven, sorted(set(mismatches)), len(neighbours)


def build_advice_prompt(
    request: CanvasAdviceRequest, spec_lines: tuple[str, ...], reset_line: str
) -> str:
    """把用户图与注册规格拼成提示词；所有用户文本按不可信数据处理。"""
    modules = {module.id: module for module in request.modules}
    focus = modules[request.focus_module_id]
    wiring, ignored = _connected_nets(request, modules)
    _, undriven, mismatches, _ = _focus_facts(request, modules)
    clean_question, _ = guard_untrusted("画布提问", request.question, max_chars=MAX_QUESTION_CHARS)

    ports = "\n".join(
        f"- {port.direction} {neutralize(port.name)}[{port.width}]" for port in focus.ports
    )
    depth = f", depth={focus.depth}" if focus.depth is not None else ""
    lines = [
        "你是 RTL 设计评审助手。只基于下面给出的用户框图与已登记规格给出建议。",
        "硬性要求：",
        "1) 不得声称仿真通过、形式证明、覆盖率、面积/时序数字；没有证据就明说不确定；",
        "2) 每条建议必须落在给定模块/端口/连线或规格条目上，basis 说明依据来源；",
        "3) 不要改写规格条目，也不要建议修改测试或放宽判定标准；",
        "4) 回答语言与用户问题一致；用户问题为英文时用英文；",
        "5) 只输出 JSON：{\"summary\": str, \"items\": [{\"title\", \"detail\", \"severity\","
        " \"basis\"}]}，items 1..8 条。",
        "",
        "## 注册规格（只读）",
        *spec_lines,
        reset_line,
        "",
        "## 用户框图（手绘，未经 elaboration）",
        f"焦点模块：{neutralize(focus.name)} (kind={focus.kind}, width={focus.width}{depth})",
        "端口：",
        ports,
        "",
        "与焦点模块相连的线：",
        *(wiring or ["- （无）"]),
        f"被忽略的线（端点不存在）：{ignored}",
        f"未驱动输入：{'、'.join(undriven) if undriven else '无'}",
        f"位宽不匹配：{'；'.join(mismatches) if mismatches else '无'}",
        "",
        clean_question,
    ]
    return "\n".join(lines)[:MAX_CONTEXT_CHARS * 2]


def _spec_lines(root: Path, design: DesignId) -> tuple[tuple[str, ...], str, int, str]:
    profile = get_design_profile(design, root=root)
    spec = load_registered_spec(profile, root=root)
    lines: list[str] = [f"design={spec.design} v{spec.version}：{spec.title}"]
    for requirement in spec.functional_requirements:
        lines.append(f"- {requirement.id}: {requirement.statement}")
    for case in spec.corner_cases:
        lines.append(f"- {case.id}: {case.condition} → {case.expected}")
    reset = [
        f"复位策略：{spec.reset_strategy}" if spec.reset_strategy else "",
        f"时钟：{spec.clocking}" if spec.clocking else "",
    ]
    reset_line = "；".join(item for item in reset if item)
    return tuple(lines), reset_line, spec.version, spec.digest()


def advise(
    request: CanvasAdviceRequest,
    *,
    env: Mapping[str, str],
    root: Path,
    llm: StructuredLLM | None = None,
    provenance: str | None = None,
) -> CanvasAdviceView:
    """生成一条建议；LLM 未配置时抛 ``LLMUnavailableError``（不伪造建议）。"""
    spec_lines, reset_line, spec_version, spec_digest = _spec_lines(root, request.design)
    modules = {module.id: module for module in request.modules}
    focus, undriven, mismatches, neighbours = _focus_facts(request, modules)
    _, ignored = _connected_nets(request, modules)

    if llm is None:
        selection = build_llm(env)
        client = selection.client
        label = selection.provenance.label()
        model = selection.provenance.model
        mode = selection.provenance.mode.value
    else:
        client = llm
        label = provenance or "injected（非真实模型）"
        model = None
        mode = "scripted"

    prompt = build_advice_prompt(request, spec_lines, reset_line)
    draft = generate_structured(
        client,
        prompt=prompt,
        schema=AdviceDraft,
        hint="只输出 summary 与 items 的 JSON；不要输出 Markdown 或代码。",
        max_attempts=2,
    )
    return CanvasAdviceView(
        summary=draft.summary,
        items=draft.items,
        provenance=label,
        model=model,
        mode=mode,
        context=CanvasAdviceContext(
            design=request.design,
            focus_module=focus.name,
            focus_kind=focus.kind,
            specification_version=spec_version,
            specification_digest=spec_digest,
            neighbours=neighbours,
            ignored_nets=ignored,
            undriven_inputs=tuple(undriven),
            width_mismatches=tuple(mismatches),
        ),
    )


__all__ = [
    "AdviceItem",
    "AdviceDraft",
    "AdviceModule",
    "AdviceNet",
    "AdvicePort",
    "CanvasAdviceContext",
    "CanvasAdviceRequest",
    "CanvasAdviceView",
    "DISCLAIMER",
    "advise",
    "build_advice_prompt",
]
