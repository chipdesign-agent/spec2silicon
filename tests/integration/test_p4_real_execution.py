"""P4-6 真实执行证据：数字只来自本机真实 Verilator / Cocotb 产生的报告文件。

单元层与 MySQL 集成层盯的是"合同不许被越过"；这一层盯的是**合同面对真实工具输出时
仍然成立**，因此这里没有任何脚本化适配器：

* 被测 RTL 是**用户导入的多文件工程**（顶层 + 子模块 + ``include`` 头），不是
  ``examples/fifo/rtl`` 下的受保护样例；它经 :func:`store_bundle` 落成 RTL Artifact，
  再由 :class:`CocotbRunner` 以 ``make.bundle_sim`` 配方真实编译；
* PASS/FAIL 只从真实 ``results.xml`` 解析（红线 1），并且回填到统一发布合同
  :class:`SimulationEvidence` / :class:`LintEvidence` 后再读一次结论；
* 覆盖率数字只从真实 ``coverage.dat`` 导出的 ``*.info`` 读（红线 8）；
* 形式化 / 综合 / 网表 / 商业仿真器一律按真实探测结果给出 ``NOT_INSTALLED``，
  不用协议模拟测试替代（红线 9）。

本机没有真实 Verilator 时整模块 skip 并写明原因；``isolation`` 显式记录为 ``none``，
不把宿主执行说成容器隔离。
"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest

from app.models.enums import ArtifactKind, Verdict
from app.models.rtl_bundle import BundleTextInput, SourceText
from app.runtime.env import eda_prefix, with_eda_on_path
from app.runtime.process import ProcessExecutor, observe_tool_calls
from app.runtime.workspace import RunWorkspace
from app.security.scope import ResourceScope
from app.storage.artifact_store import ArtifactStore, guess_media_type, sha256_of
from app.storage.unified_artifacts import AttemptNamespace, StagedArtifact
from app.tools.eda.cocotb_runner import CocotbRunner
from app.tools.eda.commercial import (
    COMMERCIAL_VENDORS,
    commercial_availability,
    probe_commercial_provider,
)
from app.tools.eda.coverage import parse_coverage
from app.tools.eda.probe import group_status, probe_tool
from app.tools.eda.results_xml import assess_results_bytes, parse_results_xml
from app.tools.eda.results_xml import testcase_verdicts as native_case_verdicts
from app.tools.eda.rtl_bundle import store_bundle
from app.tools.eda.tool_trace import ObservedToolCall, ToolTrace, redact_execution
from app.tools.eda.verilator import (
    LINT_NATIVE_FILENAME,
    VerilatorAdapter,
    lint_diagnostic_counts,
    lint_report,
)
from app.verification.provider_models import ProbeFailure
from app.workflow.unified.evidence import LintEvidence, SimulationEvidence

REPO = Path(__file__).resolve().parents[2]
EXAMPLE = REPO / "examples" / "fifo"
TESTBENCH = "verification/fifo_test.py"
EXPECTED_TESTS = 7
SEED = 20261112
DESIGN = "fifo"
SCOPE = ResourceScope.workspace_scope("it-p4real", "chip", "w-p4real", "user:it-p4real")


def _verilator_path() -> Path | None:
    candidate = eda_prefix() / "bin" / "verilator"
    if candidate.is_file():
        return candidate
    found = shutil.which("verilator")
    return Path(found) if found else None


#: 缺少真实 Verilator 时整模块 skip，并在 reason 里写清期望路径（不把"没跑"当成"跑过"）。
_SKIP_REASON = f"未找到真实 Verilator（期望 {eda_prefix() / 'bin' / 'verilator'}）"

pytestmark = [
    pytest.mark.integration,
    pytest.mark.requires_verilator,
    pytest.mark.skipif(_verilator_path() is None, reason=_SKIP_REASON),
]

# --------------------------------------------------------------- 用户导入工程

# 头部：被两个 source 文件 ``include``，只有真实 ``--relative-includes`` 才解析得到。
DEFS_HEADER = """// 环形指针推进：依赖宿主模块的 PTR_W，位宽截断天然回绕。
function automatic logic [PTR_W-1:0] fifo_next_ptr(input logic [PTR_W-1:0] ptr);
    fifo_next_ptr = ptr + 1'b1;
endfunction
"""

# 子模块：存储阵列 + 指针 + count，按 golden 语义独立实现（非 examples 下的样例文件）。
ARRAY_SOURCE = """`default_nettype none
// 用户导入工程的多文件拆分：阵列与计数只在这里维护。
module fifo_array #(
    parameter int DATA_WIDTH = 8,
    parameter int DEPTH      = 16
) (
    input  logic                  clk,
    input  logic                  rst,
    input  logic                  wr_en,
    input  logic                  rd_en,
    input  logic [DATA_WIDTH-1:0] din,
    output logic [DATA_WIDTH-1:0] dout,
    output logic                  full,
    output logic                  empty
);

    localparam int PTR_W = $clog2(DEPTH);
    localparam int CNT_W = $clog2(DEPTH) + 1;

`include "fifo_defs.svh"

    logic [DATA_WIDTH-1:0] mem [DEPTH];
    logic [PTR_W-1:0]      wr_ptr;
    logic [PTR_W-1:0]      rd_ptr;
    logic [CNT_W-1:0]      count;

    logic wr_ok;
    logic rd_ok;
    assign wr_ok  = wr_en && !full;
    assign rd_ok  = rd_en && !empty;
    assign full   = (count == CNT_W'(DEPTH));
    assign empty  = (count == '0);

    always_ff @(posedge clk) begin
        if (rst) begin
            wr_ptr <= '0;
            rd_ptr <= '0;
            count  <= '0;
            dout   <= '0;
        end else begin
            if (wr_ok) begin
                mem[wr_ptr] <= din;
                wr_ptr      <= fifo_next_ptr(wr_ptr);
            end
            if (rd_ok) begin
                dout   <= mem[rd_ptr];
                rd_ptr <= fifo_next_ptr(rd_ptr);
            end
            case ({wr_ok, rd_ok})
                2'b10:   count <= count + 1'b1;
                2'b01:   count <= count - 1'b1;
                default: count <= count;
            endcase
        end
    end

endmodule

`default_nettype wire
"""

# 顶层：只做端口转发，真实编译必须把上面两个文件一起吃进来。
TOP_SOURCE = """`default_nettype none
// 多文件工程的顶层：证明 VERILOG_SOURCES 的编号顺序与 include 闭包都来自导入资产。
module fifo #(
    parameter int DATA_WIDTH = 8,
    parameter int DEPTH      = 16
) (
    input  logic                  clk,
    input  logic                  rst,
    input  logic                  wr_en,
    input  logic                  rd_en,
    input  logic [DATA_WIDTH-1:0] din,
    output logic [DATA_WIDTH-1:0] dout,
    output logic                  full,
    output logic                  empty
);

    fifo_array #(
        .DATA_WIDTH(DATA_WIDTH),
        .DEPTH(DEPTH)
    ) u_array (
        .clk(clk),
        .rst(rst),
        .wr_en(wr_en),
        .rd_en(rd_en),
        .din(din),
        .dout(dout),
        .full(full),
        .empty(empty)
    );

endmodule

`default_nettype wire
"""

# 缺陷变体：只加不减，empty/full 必然错位；用来证明测试对导入工程真的有区分力。
BROKEN_COUNT = ARRAY_SOURCE.replace("2'b01:   count <= count - 1'b1;", "2'b01:   count <= count;")


def imported_bundle(*, array_text: str = ARRAY_SOURCE) -> BundleTextInput:
    """用户导入的多文件 RTL 工程：顺序就是编译顺序，entry 是顶层。"""

    assert BROKEN_COUNT != ARRAY_SOURCE
    return BundleTextInput(
        top=DESIGN,
        entry_file="rtl/fifo.sv",
        files=(
            SourceText(path="rtl/fifo_defs.svh", role="header", text=DEFS_HEADER),
            SourceText(path="rtl/fifo_array.sv", role="source", text=array_text),
            SourceText(path="rtl/fifo.sv", role="source", text=TOP_SOURCE),
        ),
        include_dirs=(".", "rtl"),
        parameters={"DATA_WIDTH": 8, "DEPTH": 16},
    )


def make_executor() -> ProcessExecutor:
    """宿主环境 + EDA bin 前置：与受管入口同一套 PATH 约定（隔离记录为 none）。"""

    return ProcessExecutor(base_env=with_eda_on_path(os.environ), default_cwd=REPO)


def collect_calls() -> tuple[list[ObservedToolCall], object]:
    """把真实子进程回执收进轨迹；与受管 job 入口用的是同一套观察者。"""

    calls: list[ObservedToolCall] = []

    def observer(started_at: object, finished_at: object, result: object) -> None:
        calls.append(ObservedToolCall(started_at=started_at, finished_at=finished_at,  # type: ignore[arg-type]
                                      execution=redact_execution(result)))  # type: ignore[arg-type]

    return calls, observer


#: AttemptNamespace 的三段 id 必须是 32 位十六进制；按用途固定，便于跨用例对账。
_ATTEMPT_ROOTS = {"sim": "a1", "bug": "b2", "lint": "c3", "cov": "d4"}


def attempt_namespace(tag: str) -> AttemptNamespace:
    root = _ATTEMPT_ROOTS[tag]
    return AttemptNamespace(
        scope=SCOPE, run_id=f"{root}{'0' * 30}", job_id=f"{root}{'1' * 30}",
        attempt_id=f"{root}{'2' * 30}", fence=1,
    )


def staged(root: AttemptNamespace, path: Path, *, name: str, kind: ArtifactKind) -> StagedArtifact:
    """从磁盘上的真实字节构造发布引用；摘要与体积都不许手填。"""

    data = path.read_bytes()
    return StagedArtifact(
        attempt=root, name=name, filename=path.name, kind=kind,
        media_type=guess_media_type(path.name), checksum=sha256_of(data), size_bytes=len(data),
    )


def simulate(tmp_path: Path, source: BundleTextInput, *, coverage: bool = False):
    """真实跑一次受管配方的 Cocotb 仿真，返回 ``(run, 轨迹, 存储)``。"""

    store = ArtifactStore(tmp_path / "artifacts")
    bundle = store_bundle(store, f"p4real-{DESIGN}", source)
    runner = CocotbRunner(make_executor(), store, example_dir=EXAMPLE, design=DESIGN)
    calls, observer = collect_calls()
    with observe_tool_calls(observer):
        run = runner.run(
            run_id=f"p4real-{DESIGN}", bundle=bundle, testbench=TESTBENCH,
            expected_tests=EXPECTED_TESTS, seed=SEED, cocotb_seed=SEED,
            timeout_s=1800.0, coverage=coverage,
        )
    return run, ToolTrace(calls=tuple(calls)), store, bundle


# ------------------------------------------------------------- 仿真（真实执行）


def test_imported_multifile_bundle_simulates_and_passes_for_real(tmp_path: Path) -> None:
    """导入的三文件工程真实编译仿真：PASS 只能来自真实 results.xml 的计数。"""

    source = imported_bundle()
    run, trace, store, bundle = simulate(tmp_path, source)

    assert run.execution.command_key == "make.bundle_sim"
    assert run.execution.ok is True and run.execution.timed_out is False
    assert run.bundle_digest == bundle.digest
    assert run.results_path.is_file()

    raw = run.results_path.read_bytes()
    counts = parse_results_xml(run.results_path)
    assert (counts.tests, counts.failures, counts.skipped) == (EXPECTED_TESTS, 0, 0)
    assessment = assess_results_bytes(raw, expected_tests=EXPECTED_TESTS)
    assert assessment.verdict is Verdict.PASS
    assert run.summary.counts == counts
    assert run.summary.verdict is Verdict.PASS

    # 工具轨迹：真实版本探测 + make 入口，且最后一条就是本次执行回执。
    trace.require_simulation(redact_execution(run.execution))
    assert [call.execution.command_key for call in trace.calls][-1] == "make.bundle_sim"

    # 冻结的运行配置证明被测对象是导入资产，而不是仓库 golden 回退。
    configuration = json.loads((run.results_path.parent / "run_configuration.json").read_text("utf-8"))
    assert configuration["bundle_digest"] == bundle.digest
    assert configuration["design"] == DESIGN
    assert configuration["actual_build_environment"]["isolation"] == "none"

    evidence = SimulationEvidence(
        expected_tests=EXPECTED_TESTS, counts=counts,
        result=staged(attempt_namespace("sim"), run.results_path, name="simulation_result",
                      kind=ArtifactKind.RESULTS_XML),
        tool_execution=staged(attempt_namespace("sim"), run.results_path.parent / "execution.json",
                              name="tool_execution", kind=ArtifactKind.REPORT),
        input_receipt=staged(attempt_namespace("sim"), run.results_path, name="input_receipt",
                             kind=ArtifactKind.REPORT),
        tool_trace=staged(attempt_namespace("sim"), run.results_path, name="tool_trace",
                          kind=ArtifactKind.REPORT),
    )
    assert evidence.verdict is Verdict.PASS
    assert evidence.counts.failures == 0
    assert evidence.result.checksum == sha256_of(raw)
    assert store.read_bytes(run.summary.results_xml) == raw

    # 篡改一份“全通过”的 XML 改不了已发布引用的摘要——顶替当场暴露。
    forged = run.results_path.with_name("results_forged.xml")
    forged.write_bytes(raw.replace(b'tests="7"', b'tests="99"', 1))
    assert b'tests="99"' in forged.read_bytes()
    assert sha256_of(forged.read_bytes()) != evidence.result.checksum


def test_injected_defect_in_the_imported_bundle_fails_for_real(tmp_path: Path) -> None:
    """把 count 改成只加不减：真实仿真必须 FAIL，且失败用例名来自 results.xml。"""

    run, _trace, _store, bundle = simulate(tmp_path, imported_bundle(array_text=BROKEN_COUNT))

    assert run.bundle_digest == bundle.digest
    assert run.execution.command_key == "make.bundle_sim"
    raw = run.results_path.read_bytes()
    counts = parse_results_xml(run.results_path)
    assert counts.tests == EXPECTED_TESTS
    assert counts.failures > 0, "缺陷未被现有测试发现，样本不具备区分力"
    # ``native_case_verdicts`` 是 ``testcase_verdicts`` 的别名：原名以 ``test`` 开头，
    # 直接导入会被 pytest 当作用例收集。
    failed = sorted(name for _cls, name, verdict in native_case_verdicts(raw)
                    if verdict is Verdict.FAIL)
    assert failed and len(failed) == counts.failures
    assessment = assess_results_bytes(raw, expected_tests=EXPECTED_TESTS)
    assert assessment.verdict is Verdict.FAIL
    assert run.summary.verdict is Verdict.FAIL

    evidence = SimulationEvidence(
        expected_tests=EXPECTED_TESTS, counts=counts,
        result=staged(attempt_namespace("bug"), run.results_path, name="simulation_result",
                      kind=ArtifactKind.RESULTS_XML),
        tool_execution=staged(attempt_namespace("bug"), run.results_path.parent / "execution.json",
                              name="tool_execution", kind=ArtifactKind.REPORT),
        input_receipt=staged(attempt_namespace("bug"), run.results_path, name="input_receipt",
                             kind=ArtifactKind.REPORT),
    )
    assert evidence.verdict is Verdict.FAIL


# ------------------------------------------------------------------ Lint 证据


def lint_the(tmp_path: Path, source: BundleTextInput):
    """按受管 ``job_lint`` 的同一顺序：先真实版本探测，再静态检查。

    工作区必须是受管 scratch 的直接子目录（执行器只向本次工作区授写权限），
    所以这里走 :class:`RunWorkspace`，而不是自己拼一个临时目录。
    """

    store = ArtifactStore(tmp_path / "artifacts")
    bundle = store_bundle(store, f"p4lint-{DESIGN}", source)
    adapter = VerilatorAdapter(make_executor())
    workspace = RunWorkspace.create("lint", parent_run_id=f"p4lint-{DESIGN}")
    calls, observer = collect_calls()
    with workspace.active(), observe_tool_calls(observer):
        probe = adapter.probe()
        execution = adapter.execute_bundle_lint(store=store, bundle=bundle, workspace=workspace.path)
    return probe, execution, ToolTrace(calls=tuple(calls)), bundle, store


def stage_bytes(tmp_path: Path, filename: str, data: bytes, *, kind: ArtifactKind,
                tag: str) -> StagedArtifact:
    """要归档的正文先落成真实文件，摘要与体积一律从磁盘字节算出来。"""

    path = tmp_path / filename
    path.write_bytes(data)
    return staged(attempt_namespace(tag), path, name=path.stem, kind=kind)


def test_real_lint_report_counts_match_the_native_output(tmp_path: Path) -> None:
    """导入工程真实过一次 lint：报告字节、计数与工具轨迹三者必须互相自洽。"""

    probe, execution, trace, bundle, store = lint_the(tmp_path, imported_bundle())
    assert probe.status == "OK" and probe.version
    assert not execution.timed_out
    errors, warnings = lint_diagnostic_counts(execution.combined_output)

    report = lint_report(execution)
    assert report.startswith(f"exit_code={execution.exit_code}\n".encode())
    assert len(bundle.files) == 3
    trace.require_lint(redact_execution(execution))

    # 公开入口与原始计数必须给出同一组数字：同一输入、同一工具不许有两个答案。
    # 复用装满 bundle 的那个 store——换目录就读不到已归档正文，等于另造一份证据。
    summary = VerilatorAdapter(make_executor()).lint_bundle(
        run_id="p4lint-imported", store=store, design=DESIGN, bundle=bundle,
    )
    assert (summary.error_count, summary.warning_count) == (errors, warnings)
    assert summary.exit_code == execution.exit_code
    assert summary.rtl == bundle.entry_file

    evidence = LintEvidence(
        exit_code=execution.exit_code, errors=errors, warnings=warnings,
        result=stage_bytes(tmp_path, LINT_NATIVE_FILENAME, report,
                           kind=ArtifactKind.LOG, tag="lint"),
        tool_execution=stage_bytes(tmp_path, "lint_execution.json",
                                   redact_execution(execution).model_dump_json().encode("utf-8"),
                                   kind=ArtifactKind.REPORT, tag="lint"),
        input_receipt=stage_bytes(
            tmp_path, "lint_input_receipt.json",
            json.dumps({"bundle_digest": bundle.digest,
                        "files": [item.path for item in bundle.files]},
                       ensure_ascii=False, sort_keys=True).encode("utf-8"),
            kind=ArtifactKind.REPORT, tag="lint"),
        tool_trace=stage_bytes(tmp_path, "lint_tool_trace.json", trace.model_dump_json().encode("utf-8"),
                               kind=ArtifactKind.REPORT, tag="lint"),
    )
    assert evidence.verdict is (Verdict.PASS if errors == 0 else Verdict.FAIL)
    assert evidence.result.filename == LINT_NATIVE_FILENAME
    assert evidence.result.checksum == sha256_of(report)
    assert evidence.input_receipt.checksum == sha256_of(
        json.dumps({"bundle_digest": bundle.digest,
                    "files": [item.path for item in bundle.files]},
                   ensure_ascii=False, sort_keys=True).encode("utf-8"))


# ---------------------------------------------------------- 覆盖率（真实执行）


def test_bundle_coverage_numbers_come_from_the_real_dat(tmp_path: Path) -> None:
    """覆盖率只能来自真实 ``coverage.dat`` 导出的 info；数字与原始文件逐项对齐。"""

    run, _trace, store, _bundle = simulate(tmp_path, imported_bundle(), coverage=True)
    root = run.results_path.parent
    assert run.coverage_error is None, run.coverage_error
    dat = root / "coverage.dat"
    assert dat.is_file() and dat.stat().st_size > 0
    report = parse_coverage(root / "coverage.info", root / "toggle.info", root / "summary.txt")
    assert report.line.total > 0 and 0 < report.line.hit <= report.line.total
    assert report.toggle.total > 0 and report.toggle.hit <= report.toggle.total
    # 聚合数字必须等于逐文件明细求和，不允许"额外算一个总数"。
    assert sum(item.line.total for item in report.per_file) == report.line.total
    assert sum(item.line.hit for item in report.per_file) == report.line.hit
    assert sum(item.toggle.total for item in report.per_file) == report.toggle.total
    raw = dat.read_text("utf-8", errors="replace")
    info = (root / "coverage.info").read_text("utf-8", errors="replace")
    toggle_info = (root / "toggle.info").read_text("utf-8", errors="replace")
    assert "SF:" not in raw  # coverage.dat 是 Verilator 原生格式，不是 lcov
    assert "SF:" in info and "DA:" in info  # 行数来自 line 类型的 LCOV DA
    assert "BRDA:" in toggle_info  # 翻转点来自 toggle 类型的 LCOV BRDA
    assert run.execution.exit_code == 0
    counts = parse_results_xml(run.results_path)
    assert (counts.tests, counts.failures) == (EXPECTED_TESTS, 0)
    # 归档引用必须能读回原字节（数字背后可检索）。
    assert run.coverage_artifacts
    for ref in run.coverage_artifacts:
        assert store.read_bytes(ref) is not None


# --------------------------------------- 缺失工具：真实探测，不许假装成功


def test_missing_frontend_tools_report_not_installed() -> None:
    """yosys / sby / openroad / 商业仿真器缺失时必须是 NOT_INSTALLED，不是 PASS。"""

    executor = make_executor()
    items = {name: probe_tool(executor, name)
             for name in ("yosys", "slang", "sby", "z3", "netlistsvg", "openroad")}
    blocked = {name: item.status for name, item in items.items()}
    assert set(blocked.values()) <= {"OK", "NOT_INSTALLED", "UNSUPPORTED"}
    assert group_status(list(items.values())) in {"NOT_INSTALLED", "UNSUPPORTED", "OK"}
    # 本机探测结论写死进证据：形式化/综合/网表/后端链路当前不可能给出 PASS。
    for name in ("yosys", "slang", "sby", "z3", "netlistsvg", "openroad"):
        assert blocked[name] == "NOT_INSTALLED", f"{name} 现场与探测记录不一致：{items[name].reason}"

    assert set(COMMERCIAL_VENDORS) == {"vcs", "xcelium", "questa"}
    for vendor in COMMERCIAL_VENDORS:
        availability = commercial_availability(vendor)
        assert availability.failure is ProbeFailure.NOT_INSTALLED, availability.detail
        assert availability.installed is False and availability.executable_locally is False
        findings = probe_commercial_provider(vendor)
        assert findings.failure is ProbeFailure.NOT_INSTALLED
        # 本地没装着：四个事实全空，一条能力也给不出（红线 2/9）。
        assert findings.tools == () and findings.reachable is False
        assert findings.protocol_ok is False and findings.auth_ok is False
