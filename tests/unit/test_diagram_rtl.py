"""图 → RTL 候选：确定性检查、接口对齐与失败边界。

只验证"能从图与模块头直接判定"的事；行为正确性不在本文件断言范围内，
那只能由真实仿真建立（红线 1）。
"""

from __future__ import annotations

import pytest

from app.agent.llm import ScriptedLLM
from app.design.diagram_rtl import (
    DiagramGenerateRequest,
    build_generation_prompt,
    check_rtl,
    generate_diagram_rtl,
    lint_diagram,
    render_diagram,
    top_ports,
)
from app.errors import DesignGenerationError, InvalidRequestError
from app.runtime.workspace import repository_root

ROOT = repository_root()

PORTS = [
    {"id": "clk", "name": "clk", "direction": "output", "width": 1},
    {"id": "rst", "name": "rst", "direction": "output", "width": 1},
    {"id": "din", "name": "din", "direction": "output", "width": 8},
    {"id": "dout", "name": "dout", "direction": "input", "width": 8},
]

BLOCKS = [
    {"id": "clk", "name": "clk", "kind": "io", "width": 1, "io_direction": "input",
     "ports": [PORTS[0]]},
    {"id": "rst", "name": "rst", "kind": "io", "width": 1, "io_direction": "input",
     "ports": [PORTS[1]]},
    {"id": "din", "name": "din", "kind": "io", "width": 8, "io_direction": "input",
     "ports": [PORTS[2]]},
    {"id": "dout", "name": "dout", "kind": "io", "width": 8, "io_direction": "output",
     "ports": [PORTS[3]]},
    {"id": "reg", "name": "out_reg", "kind": "register", "width": 8,
     "ports": [
         {"id": "d", "name": "d", "direction": "input", "width": 8},
         {"id": "q", "name": "q", "direction": "output", "width": 8},
         {"id": "c", "name": "clk", "direction": "input", "width": 1},
     ]},
]

NETS = [
    {"from_module": "din", "from_port": "din", "to_module": "reg", "to_port": "d"},
    {"from_module": "reg", "from_port": "q", "to_module": "dout", "to_port": "dout"},
]

RTL = """```systemverilog
module fifo(
  input  logic       clk,
  input  logic       rst,
  input  logic [7:0] din,
  output logic [7:0] dout
);
  always_ff @(posedge clk) begin
    if (rst) dout <= '0;
    else     dout <= din;
  end
endmodule
```"""


def request(**overrides: object) -> DiagramGenerateRequest:
    payload: dict[str, object] = {
        "design_key": "fifo",
        "top_module": "fifo",
        "requirement": "Register the input with a synchronous reset.",
        "blocks": BLOCKS,
        "nets": NETS,
    }
    payload.update(overrides)
    return DiagramGenerateRequest.model_validate(payload)


# ------------------------------------------------------------------ 图的确定性检查


def test_top_ports_follow_io_direction_not_inner_port_direction() -> None:
    ports = top_ports(request())
    assert [(port.name, port.direction, port.width) for port in ports] == [
        ("clk", "input", 1),
        ("rst", "input", 1),
        ("din", "input", 8),
        ("dout", "output", 8),
    ]


def test_top_ports_reject_missing_or_duplicate_pins() -> None:
    with pytest.raises(InvalidRequestError):
        top_ports(request(blocks=[BLOCKS[-1]], nets=[]))
    duplicated = BLOCKS + [{**BLOCKS[0], "id": "clk2"}]
    with pytest.raises(InvalidRequestError):
        top_ports(request(blocks=duplicated))


def test_lint_reports_broken_direction_and_width_but_not_style() -> None:
    assert lint_diagram(request()) == ()
    broken = [{"from_module": "din", "from_port": "din", "to_module": "ghost", "to_port": "d"}]
    assert [issue.code for issue in lint_diagram(request(nets=broken))] == ["net-broken"]
    reversed_net = [
        {"from_module": "dout", "from_port": "dout", "to_module": "reg", "to_port": "d"}
    ]
    assert [issue.code for issue in lint_diagram(request(nets=reversed_net))] == [
        "net-direction"
    ]
    wide = [
        {"from_module": "clk", "from_port": "clk", "to_module": "reg", "to_port": "d"}
    ]
    assert [issue.code for issue in lint_diagram(request(nets=wide))] == ["net-width"]


def test_render_diagram_and_prompt_keep_constraints_explicit() -> None:
    rendered = render_diagram(request())
    assert "out_reg (kind=register, width=8)" in rendered
    assert "- din.din -> reg.d" in rendered
    prompt = build_generation_prompt(request(), top_ports(request()), ())
    assert "只输出一个 module，名字必须是 fifo" in prompt
    assert "不得使用 `include" in prompt
    assert "systemverilog" in prompt


# ------------------------------------------------------------------ RTL 接口对齐


def test_check_rtl_accepts_matching_interface_and_reports_widths() -> None:
    checks, warnings = check_rtl(
        RTL.strip("`").replace("```systemverilog", "").replace("```", ""),
        top_module="fifo",
        ports=top_ports(request()),
    )
    assert warnings == ()
    assert len(checks) == 4


def test_check_rtl_rejects_interface_drift() -> None:
    source = "module fifo(input logic clk); endmodule\n"
    with pytest.raises(DesignGenerationError) as missing:
        check_rtl(source, top_module="fifo", ports=top_ports(request()))
    assert "missing port" in str(missing.value.public_dict())

    wrong_top = RTL.replace("module fifo(", "module other(")
    with pytest.raises(DesignGenerationError):
        check_rtl(wrong_top, top_module="fifo", ports=top_ports(request()))


def test_check_rtl_rejects_placeholder_and_include() -> None:
    with pytest.raises(DesignGenerationError):
        check_rtl(
            "module fifo(); // TODO\nendmodule\n", top_module="fifo", ports=top_ports(request())
        )
    with pytest.raises(DesignGenerationError):
        check_rtl(
            "`include \"x.svh\"\nmodule fifo(); endmodule\n",
            top_module="fifo",
            ports=top_ports(request()),
        )


def test_symbolic_width_is_a_warning_not_a_guess() -> None:
    source = (
        "module fifo(input logic clk, input logic rst,"
        " input logic [DATA_WIDTH-1:0] din, output logic [7:0] dout);\n"
        "endmodule\n"
    )
    checks, warnings = check_rtl(source, top_module="fifo", ports=top_ports(request()))
    assert any("symbolic" in item for item in warnings)


# ------------------------------------------------------------------ 生成路径


def test_generate_returns_candidate_without_touching_any_store() -> None:
    view = generate_diagram_rtl(request(), env={}, root=ROOT, llm=ScriptedLLM([RTL]))
    assert view.generated is True
    assert view.attempts == 1
    assert view.spec_source == "registry"
    assert view.spec_digest is not None
    assert view.files[0].path == "fifo.sv"
    assert view.files[0].text.startswith("module fifo(")
    assert "not a simulation" in view.disclaimer


def test_generate_retries_once_then_fails_closed() -> None:
    drifted = RTL.replace(" input  logic       rst,", "")
    view = generate_diagram_rtl(
        request(), env={}, root=ROOT, llm=ScriptedLLM([drifted, RTL]), entry_file="rtl/fifo.sv"
    )
    assert view.attempts == 2
    assert view.files[0].path == "rtl/fifo.sv"
    with pytest.raises(DesignGenerationError):
        generate_diagram_rtl(request(), env={}, root=ROOT, llm=ScriptedLLM([drifted, drifted]))


def test_unregistered_design_falls_back_to_requirement_only() -> None:
    view = generate_diagram_rtl(
        request(design_key="my_filter", top_module="fifo"),
        env={},
        root=ROOT,
        llm=ScriptedLLM([RTL]),
    )
    assert view.spec_source == "requirement"
    assert view.spec_digest is None


def test_lint_failure_stops_before_the_model_is_called() -> None:
    class _Exploding:
        def generate(self, *, prompt: str, hint: str = "") -> str:
            raise AssertionError("model must not be called for an invalid diagram")

    with pytest.raises(InvalidRequestError):
        generate_diagram_rtl(
            request(nets=[{"from_module": "ghost", "from_port": "x",
                           "to_module": "reg", "to_port": "d"}]),
            env={},
            root=ROOT,
            llm=_Exploding(),  # type: ignore[arg-type]
        )
