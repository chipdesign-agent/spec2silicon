"""图 → RTL 候选：把用户画的块图 + 需求交给模型产出一份候选源码。

边界（与红线 1/8/9 对齐，改口径先改这里与文档）：

* 图是**意图**，RTL 是**产物**；本模块只产出候选文本，不写草稿、不建 revision、
  不产生任何 PASS。行为正确性只能由真实仿真建立；
* 生成前后各有一道确定性检查：图本身能判定的错误（端点不存在、方向、位宽、
  重名、缺 io）直接 422；生成结果必须与图上 io 端口集合逐项对齐，对不上就
  重试，仍对不上就报错——不返回"看起来能用"的代码；
* 端口宽度只在字面量可解析时比对；符号表达式（如 ``DATA_WIDTH-1:0``）记为
  warning 而不是猜一个值；
* 规格取注册表里的只读副本；设计未登记时只用需求文本，并在响应里注明来源；
* 未配置 LLM 时抛 :class:`LLMUnavailableError`（503），不伪造 RTL。
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.agent.designers import extract_systemverilog
from app.agent.llm import StructuredLLM
from app.agent.llm_factory import LLMSelection, build_llm
from app.agent.patches import PatchRejected, extract_interface
from app.agent.prompt_guard import guard_untrusted, neutralize
from app.errors import ChipDesignError, DesignGenerationError, InvalidRequestError
from app.verification.registry import get_design_profile, load_registered_spec

MAX_BLOCKS = 64
MAX_PORTS_PER_BLOCK = 24
MAX_NETS = 256
MIN_REQUIREMENT_CHARS = 8
MAX_REQUIREMENT_CHARS = 4000
MAX_ATTEMPTS = 2

DIAGRAM_DISCLAIMER = (
    "Generated RTL is a candidate derived from the block diagram and the requirement. "
    "It is not a simulation, lint, formal proof or sign-off result; only a run with real "
    "execution evidence can pass."
)

_TOP_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_INCLUDE_RE = re.compile(r"^\s*`include\b", re.MULTILINE)
_MODULE_RE = re.compile(r"\bmodule\b")
_PLACEHOLDER_RE = re.compile(r"\b(TODO|FIXME|XXX)\b")
_INT_RE = re.compile(r"^\d+$")
_RANGE_RE = re.compile(r"^(\d+)\s*:\s*(\d+)$")

BlockKind = Literal["io", "register", "counter", "mux", "alu", "logic", "fifo", "memory"]


class DiagramPort(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=16)
    name: str = Field(min_length=1, max_length=40)
    direction: Literal["input", "output"]
    width: int = Field(ge=1, le=1024)


class DiagramBlock(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=16)
    name: str = Field(min_length=1, max_length=40)
    kind: BlockKind
    width: int = Field(ge=1, le=1024)
    depth: int | None = Field(default=None, ge=1, le=65536)
    #: 仅 io 块：这一脚是顶层输入还是顶层输出。
    io_direction: Literal["input", "output"] | None = None
    ports: tuple[DiagramPort, ...] = Field(min_length=1, max_length=MAX_PORTS_PER_BLOCK)

    @model_validator(mode="after")
    def _unique_ports(self) -> DiagramBlock:
        ids = [port.id for port in self.ports]
        if len(ids) != len(set(ids)):
            raise ValueError("端口 id 在同一块内必须唯一")
        if self.kind == "io" and self.io_direction is None:
            raise ValueError("io 块必须声明 io_direction")
        return self


class DiagramNet(BaseModel):
    model_config = ConfigDict(extra="forbid")

    from_module: str = Field(min_length=1, max_length=16)
    from_port: str = Field(min_length=1, max_length=16)
    to_module: str = Field(min_length=1, max_length=16)
    to_port: str = Field(min_length=1, max_length=16)


class DiagramGenerateRequest(BaseModel):
    """一次生成请求：图 + 需求 + 顶层名；不接受客户端塞入自己的规格或证据。"""

    model_config = ConfigDict(extra="forbid")

    design_key: str = Field(min_length=1, max_length=64)
    top_module: str = Field(min_length=1, max_length=64)
    requirement: str = Field(
        min_length=MIN_REQUIREMENT_CHARS, max_length=MAX_REQUIREMENT_CHARS
    )
    blocks: tuple[DiagramBlock, ...] = Field(min_length=1, max_length=MAX_BLOCKS)
    nets: tuple[DiagramNet, ...] = Field(default=(), max_length=MAX_NETS)

    @model_validator(mode="after")
    def _known_endpoints(self) -> DiagramGenerateRequest:
        if not _TOP_RE.match(self.top_module):
            raise ValueError("top_module 必须是合法标识符")
        ids = [block.id for block in self.blocks]
        if len(ids) != len(set(ids)):
            raise ValueError("块 id 必须唯一")
        if self.requirement.strip() == "":
            raise ValueError("需求不能是空白")
        return self


class DiagramIssue(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: Literal[
        "net-broken",
        "net-direction",
        "net-width",
        "name-empty",
        "name-duplicate",
        "port-name-duplicate",
        "no-io",
    ]
    message: str
    block_id: str | None = None


class CandidateFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str
    role: Literal["source", "header"] = "source"
    text: str


class DiagramGenerateView(BaseModel):
    """候选源码 + 可判定的检查结论；不含任何执行证据。"""

    generated: Literal[True] = True
    design_key: str
    top_module: str
    files: tuple[CandidateFile, ...]
    ports: tuple[DiagramPort, ...]
    checks: tuple[str, ...]
    warnings: tuple[str, ...] = ()
    rationale: str
    provenance: str
    model: str | None = None
    mode: str
    spec_source: Literal["registry", "requirement"]
    spec_digest: str | None = None
    attempts: int
    disclaimer: str = DIAGRAM_DISCLAIMER


@dataclass(frozen=True)
class _Diagram:
    blocks: Mapping[str, DiagramBlock]
    nets: Sequence[DiagramNet]


def _diagram(request: DiagramGenerateRequest) -> _Diagram:
    return _Diagram(blocks={block.id: block for block in request.blocks}, nets=request.nets)


def _flip(direction: str) -> str:
    return "output" if direction == "input" else "input"


def top_ports(request: DiagramGenerateRequest) -> tuple[DiagramPort, ...]:
    """顶层端口 = io 块的 ``io_direction``；名字取块名，宽度取块宽。

    io 块的内部端口方向与顶层方向相反（顶层输入是图的源），因此以
    ``io_direction`` 为准，缺省时按内部端口取反——两者都没有才报错。
    """

    ports: list[DiagramPort] = []
    for block in request.blocks:
        if block.kind != "io":
            continue
        direction = block.io_direction or _flip(block.ports[0].direction)
        if direction not in ("input", "output"):
            raise InvalidRequestError("io 块方向非法", block=block.name)
        ports.append(
            DiagramPort(
                id=block.id, name=block.name, direction=direction, width=block.width
            )
        )
    names = [port.name for port in ports]
    if len(names) != len(set(names)):
        raise InvalidRequestError("顶层端口名重复，无法确定引脚归属", names=sorted(names))
    if not ports:
        raise InvalidRequestError("图上没有 io 块，无法推导顶层端口")
    return tuple(ports)


def lint_diagram(request: DiagramGenerateRequest) -> tuple[DiagramIssue, ...]:
    """只报图上可判定的错误；这些错误会让检查失败，不进入生成。"""

    diagram = _diagram(request)
    issues: list[DiagramIssue] = []
    seen: dict[str, str] = {}
    for block in request.blocks:
        key = block.name.strip().lower()
        if not key:
            issues.append(
                DiagramIssue(code="name-empty", message="A block has an empty name.", block_id=block.id)
            )
            continue
        if key in seen:
            issues.append(
                DiagramIssue(
                    code="name-duplicate",
                    message=f'Duplicate block name "{block.name}" (also used by {seen[key]}).',
                    block_id=block.id,
                )
            )
        else:
            seen[key] = block.id
        names = [port.name for port in block.ports]
        if len(names) != len(set(names)):
            issues.append(
                DiagramIssue(
                    code="port-name-duplicate",
                    message=f"Block {block.name} declares duplicate port names.",
                    block_id=block.id,
                )
            )

    for net in request.nets:
        source = diagram.blocks.get(net.from_module)
        target = diagram.blocks.get(net.to_module)
        if source is None or target is None:
            issues.append(
                DiagramIssue(
                    code="net-broken",
                    message=(
                        f"Net {net.from_module}.{net.from_port} -> "
                        f"{net.to_module}.{net.to_port} points at a missing block."
                    ),
                )
            )
            continue
        source_port = next((port for port in source.ports if port.id == net.from_port), None)
        target_port = next((port for port in target.ports if port.id == net.to_port), None)
        if source_port is None or target_port is None:
            issues.append(
                DiagramIssue(
                    code="net-broken",
                    message=(
                        f"Net {source.name}.{net.from_port} -> "
                        f"{target.name}.{net.to_port} points at a missing port."
                    ),
                    block_id=target.id,
                )
            )
            continue
        if source_port.direction != "output" or target_port.direction != "input":
            issues.append(
                DiagramIssue(
                    code="net-direction",
                    message=(
                        f"Net {source.name}.{source_port.name} -> "
                        f"{target.name}.{target_port.name} must go from an output to an input."
                    ),
                    block_id=target.id,
                )
            )
            continue
        if source_port.width != target_port.width:
            issues.append(
                DiagramIssue(
                    code="net-width",
                    message=(
                        f"Width mismatch: {source.name}.{source_port.name}"
                        f"[{source_port.width}] -> {target.name}.{target_port.name}"
                        f"[{target_port.width}]."
                    ),
                    block_id=target.id,
                )
            )
    return tuple(issues)


def render_diagram(request: DiagramGenerateRequest) -> str:
    """把图压成确定性文本：所有用户文本都按不可信数据中和。"""

    lines: list[str] = ["## 用户块图（手绘，未经 elaboration）"]
    for block in request.blocks:
        depth = f", depth={block.depth}" if block.depth is not None else ""
        io = f", io_direction={block.io_direction}" if block.kind == "io" else ""
        lines.append(
            f"- {neutralize(block.name)} (kind={block.kind}, width={block.width}{depth}{io})"
        )
        for port in block.ports:
            lines.append(
                f"    {port.direction} {neutralize(port.name)}[{port.width}]"
            )
    lines.append("## 连线")
    if not request.nets:
        lines.append("- （无）")
    for net in request.nets:
        lines.append(
            f"- {net.from_module}.{net.from_port} -> {net.to_module}.{net.to_port}"
        )
    return "\n".join(lines)


def _spec_lines(root: Path, design_key: str) -> tuple[tuple[str, ...], str, str | None]:
    """登记设计取只读规格；未登记返回空并注明来源。"""

    try:
        profile = get_design_profile(design_key, root=root)
        spec = load_registered_spec(profile, root=root)
    except (ChipDesignError, KeyError, ValueError):
        return (), "requirement", None
    lines: list[str] = [f"design={spec.design} v{spec.version}：{spec.title}"]
    for requirement in spec.functional_requirements:
        lines.append(f"- {requirement.id}: {requirement.statement}")
    for case in spec.corner_cases:
        lines.append(f"- {case.id}: {case.condition} → {case.expected}")
    return tuple(lines), "registry", spec.digest()


def build_generation_prompt(
    request: DiagramGenerateRequest,
    ports: Sequence[DiagramPort],
    spec_lines: Sequence[str],
) -> str:
    clean_requirement, _ = guard_untrusted(
        "需求", request.requirement, max_chars=MAX_REQUIREMENT_CHARS
    )
    pin_lines = [
        f"- {port.direction} {port.name}[{port.width}]" for port in ports
    ]
    lines = [
        "你是 RTL 设计工程师。根据下面的块图、顶层引脚与需求，输出一份完整的 SystemVerilog 源码。",
        "硬性要求：",
        f"1) 只输出一个 module，名字必须是 {request.top_module}；不得使用 `include；",
        "2) 顶层端口必须与下面列出的引脚逐项一致（名字、方向、位宽），不增不减；",
        "3) 不得输出 TODO/FIXME 占位、不得省略实现、不得包含测试或断言文件；",
        "4) 复位策略与时序语义以注册规格（若给出）和需求为准，冲突时以规格为准；",
        "5) 只输出**恰好一个** ```systemverilog 围栏代码块，块内是完整源码；围栏外不要任何解释。",
        "",
        "## 顶层引脚（必须完全一致）",
        *pin_lines,
        "",
    ]
    if spec_lines:
        lines += ["## 注册规格（只读，不得改写）", *spec_lines, ""]
    lines += [
        render_diagram(request),
        "",
        "## 需求",
        clean_requirement,
    ]
    return "\n".join(lines)


def _literal_width(text: str) -> int | None:
    cleaned = text.strip().strip("[]").strip()
    if _INT_RE.match(cleaned):
        value = int(cleaned)
        return value if value >= 1 else None
    match = _RANGE_RE.match(cleaned)
    if match is not None:
        high, low = int(match.group(1)), int(match.group(2))
        if high >= low:
            return high - low + 1
    return None


def check_rtl(
    text: str, *, top_module: str, ports: Sequence[DiagramPort]
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """校验源码与图的接口：返回 (checks, warnings)，有不一致就抛错。

    只做确定性比对；行为等价性不在这里判定，也不假装判定过。
    """

    if _INCLUDE_RE.search(text):
        raise DesignGenerationError("生成的 RTL 含 `include：必须是单文件自包含模块")
    if _PLACEHOLDER_RE.search(text):
        raise DesignGenerationError("生成的 RTL 含 TODO/FIXME 占位，拒绝作为候选")
    if len(_MODULE_RE.findall(text)) != 1:
        raise DesignGenerationError("生成的 RTL 必须恰好包含一个 module 声明")
    try:
        interface = extract_interface(text)
    except PatchRejected as exc:
        raise DesignGenerationError(
            "生成的 RTL 模块头无法解析", detail=exc.message
        ) from exc
    if interface.name != top_module:
        raise DesignGenerationError(
            "生成的顶层模块名与请求不一致",
            expected=top_module,
            actual=interface.name,
        )

    checks: list[str] = []
    warnings: list[str] = []
    actual = {port.name: port for port in interface.ports}
    problems: list[str] = []
    for expected in ports:
        found = actual.pop(expected.name, None)
        if found is None:
            problems.append(f"missing port {expected.name} ({expected.direction})")
            continue
        if found.direction != expected.direction:
            problems.append(
                f"{expected.name}: expected {expected.direction}, got {found.direction}"
            )
            continue
        width = _literal_width(found.width)
        if width is None:
            warnings.append(
                f"{expected.name}: width '{found.width}' is symbolic; not compared to "
                f"diagram width {expected.width}"
            )
            continue
        if width != expected.width:
            problems.append(f"{expected.name}: expected width {expected.width}, got {width}")
            continue
        checks.append(f"{expected.name}: {expected.direction}[{width}] matches the diagram")
    for extra in actual:
        problems.append(f"unexpected port {extra} is not in the diagram")
    if problems:
        raise DesignGenerationError("生成的 RTL 与图接口不一致", problems=problems)
    return tuple(checks), tuple(warnings)


def _candidate_file(path: str, text: str) -> CandidateFile:
    return CandidateFile(path=path, role="source", text=text.rstrip() + "\n")


def generate_diagram_rtl(
    request: DiagramGenerateRequest,
    *,
    env: Mapping[str, str],
    root: Path,
    llm: StructuredLLM | None = None,
    selection: LLMSelection | None = None,
    entry_file: str | None = None,
) -> DiagramGenerateView:
    """生成候选 RTL；任何检查不过都抛错，不返回半成品。"""

    issues = lint_diagram(request)
    if issues:
        raise InvalidRequestError(
            "块图存在可判定的错误，未进入生成",
            issues=[issue.model_dump(mode="json") for issue in issues],
        )
    ports = top_ports(request)

    if llm is None:
        selection = selection or build_llm(env)
        client = selection.client
        label = selection.provenance.label()
        model = selection.provenance.model
        mode = selection.provenance.mode.value
    else:
        client = llm
        label = "injected（非真实模型）"
        model = None
        mode = "scripted"

    spec_lines, spec_source, spec_digest = _spec_lines(root, request.design_key)
    prompt = build_generation_prompt(request, ports, spec_lines)

    last_error: DesignGenerationError | None = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        raw = client.generate(
            prompt=prompt, hint="只输出一个 ```systemverilog 代码块，块外不要文字。"
        )
        code = extract_systemverilog(raw, design=request.top_module)
        try:
            checks, warnings = check_rtl(code, top_module=request.top_module, ports=ports)
        except DesignGenerationError as exc:
            last_error = exc
            continue
        return DiagramGenerateView(
            design_key=request.design_key,
            top_module=request.top_module,
            files=(_candidate_file(entry_file or f"{request.top_module}.sv", code),),
            ports=ports,
            checks=checks,
            warnings=warnings,
            rationale=(
                f"{len(code)} 字符；{len(request.blocks)} 块 / {len(request.nets)} 连线；"
                f"attempt={attempt}"
            ),
            provenance=label,
            model=model,
            mode=mode,
            spec_source=spec_source,  # type: ignore[arg-type]
            spec_digest=spec_digest,
            attempts=attempt,
        )
    assert last_error is not None
    raise last_error


__all__ = [
    "CandidateFile",
    "DIAGRAM_DISCLAIMER",
    "DiagramBlock",
    "DiagramGenerateRequest",
    "DiagramGenerateView",
    "DiagramIssue",
    "DiagramNet",
    "DiagramPort",
    "build_generation_prompt",
    "check_rtl",
    "generate_diagram_rtl",
    "lint_diagram",
    "render_diagram",
    "top_ports",
]
