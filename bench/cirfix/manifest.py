"""CirFix 子集适配清单（Phase E1 A 项）。

本模块只描述"要适配哪些题、每题的语义与端口"，不生成任何文件；生成由
``bench.cirfix.adapt`` 完成，真跑验证由 ``bench.cirfix.validate`` 完成。

来源（不得替换成别的 fork，核对记录见 ``bench/cirfix/upstream_info.json``）：:

    repo    : https://github.com/pasantiesteban/CirFix_Repair.git（CirFix 原仓库的 fork）
    commit  : c1eaf65e30bf823c0b7f2e8562c0595502c850f2
    license : MIT (c) 2021 Hammad Ahmad

口径说明
--------
* 只取 6 个"小而完整"的 benchmark（decoder_3_to_8 / first_counter_overflow /
  flip_flop / fsm_full / lshift_reg / mux_4_1）；opencores、sdram_controller
  目录含大量 iverilog 专有 testbench 与归档垃圾文件，整目录不适配，见 ``SKIPPED``。
* 每个 benchmark 的**官方修复版**（``<bench>.v``）作为 golden，缺陷变体作为 buggy。
* 每题都有可见 + 隐藏两套 cocotb 测试，隐藏集必须由独立参考模型驱动。
* 上限 20 题；其余变体写入 ``SKIPPED`` 并给出原因，不做静默丢弃。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

BENCH_DIR = Path(__file__).resolve().parent
UPSTREAM_DIR = BENCH_DIR / "upstream"
BENCHMARKS_DIR = UPSTREAM_DIR / "benchmarks"
TEMPLATES_DIR = BENCH_DIR / "templates"
CASES_OUT = BENCH_DIR / "cases.json"
VALIDATION_OUT = BENCH_DIR / "validation.json"

SOURCE_REPO = "https://github.com/pasantiesteban/CirFix_Repair.git"
SOURCE_UPSTREAM = "https://github.com/pasantiesteban/CirFix"
SOURCE_COMMIT = "c1eaf65e30bf823c0b7f2e8562c0595502c850f2"
SOURCE_COMMIT_DATE = "2022-03-25"
SOURCE_LICENSE = "MIT"


@dataclass(frozen=True)
class Port:
    name: str
    direction: str  # input / output
    width: int
    description: str


@dataclass(frozen=True)
class Benchmark:
    """一个 CirFix benchmark（= 一个设计 + 一族缺陷变体）。"""

    name: str  # 上游目录名
    module: str  # 顶层模块名（与文件名不同，务必按此例化）
    fixed_file: str  # 官方修复版文件名
    summary: str
    clocking: str
    reset_strategy: str
    ports: tuple[Port, ...]
    requirements: tuple[tuple[str, str], ...]
    corners: tuple[tuple[str, str, str], ...]

    @property
    def visible_tests(self) -> int:
        return count_tests(TEMPLATES_DIR / self.name / "visible.py")

    @property
    def hidden_tests(self) -> int:
        return count_tests(TEMPLATES_DIR / self.name / "hidden.py")


def count_tests(path: Path) -> int:
    """按 ``@cocotb.test()`` 出现次数统计用例数（避免手抄 EXPECTED_TESTS 抄错）。"""
    return path.read_text(encoding="utf-8").count("@cocotb.test()")


BENCHMARKS: dict[str, Benchmark] = {
    "decoder_3_to_8": Benchmark(
        name="decoder_3_to_8",
        module="decoder_3to8",
        fixed_file="decoder_3_to_8.v",
        summary="3-8 译码器，高有效使能 en，低有效输出 Y7..Y0，纯组合。",
        clocking="无时钟（纯组合逻辑）",
        reset_strategy="无复位（纯组合逻辑）",
        ports=(
            Port("en", "input", 1, "高有效使能"),
            Port("A", "input", 1, "地址最高位"),
            Port("B", "input", 1, "地址中间位"),
            Port("C", "input", 1, "地址最低位"),
            Port("Y0", "output", 1, "地址 000 对应输出（低有效）"),
            Port("Y1", "output", 1, "地址 001 对应输出（低有效）"),
            Port("Y2", "output", 1, "地址 010 对应输出（低有效）"),
            Port("Y3", "output", 1, "地址 011 对应输出（低有效）"),
            Port("Y4", "output", 1, "地址 100 对应输出（低有效）"),
            Port("Y5", "output", 1, "地址 101 对应输出（低有效）"),
            Port("Y6", "output", 1, "地址 110 对应输出（低有效）"),
            Port("Y7", "output", 1, "地址 111 对应输出（低有效）"),
        ),
        requirements=(
            ("FR-001", "en=0 时 8 个输出全部为 1（低有效输出、高有效使能）。"),
            ("FR-002", "en=1 时按 {A,B,C} 选中唯一一路拉低，其余 7 路保持 1（一热）。"),
            ("FR-003", "地址映射固定：Y0=000、Y1=001、Y2=010、Y3=011、Y4=100、Y5=101、"
                       "Y6=110、Y7=111。"),
            ("FR-004", "输出是输入的直接组合函数，无时钟、无时序元件、无锁存。"),
            ("FR-005", "未使能时输出不得受 ABC 影响（保持全 1）。"),
        ),
        corners=(
            ("CC-001", "{en,A,B,C}=4'b1000", "Y0=0，Y1..Y7=1"),
            ("CC-002", "{en,A,B,C}=4'b1111", "Y7=0，Y0..Y6=1"),
            ("CC-003", "en=0，ABC 任意", "8 个输出全为 1"),
        ),
    ),
    "first_counter_overflow": Benchmark(
        name="first_counter_overflow",
        module="first_counter",
        fixed_file="first_counter_overflow.v",
        summary="4 位向上计数器，同步高有效复位、高有效使能，计满后置 overflow 标志。",
        clocking="单时钟 clk，上升沿更新寄存器",
        reset_strategy="同步高有效复位（reset=1 的时钟沿清零）",
        ports=(
            Port("clk", "input", 1, "时钟"),
            Port("reset", "input", 1, "同步高有效复位"),
            Port("enable", "input", 1, "高有效计数使能"),
            Port("counter_out", "output", 4, "当前计数值"),
            Port("overflow_out", "output", 1, "溢出标志（置位后保持到复位）"),
        ),
        requirements=(
            ("FR-001", "reset=1 的时钟沿后 counter_out=0，overflow_out=0（复位优先于 enable）。"),
            ("FR-002", "reset=0 且 enable=1 时 counter_out 每拍加 1，4 位自然回绕 15→0。"),
            ("FR-003", "reset=0 且 enable=0 时 counter_out 保持原值。"),
            ("FR-004", "当本拍开始前 counter_out==15 时，本拍沿后 overflow_out 置 1 并保持。"),
            ("FR-005", "overflow_out 只在复位或上述条件成立时改变，其余拍保持。"),
        ),
        corners=(
            ("CC-001", "counter_out=15 且 enable=1", "下一拍 counter_out=0，overflow_out=1"),
            ("CC-002", "reset=1 且 enable=1 同拍", "counter_out=0（复位获胜）"),
            ("CC-003", "overflow_out=1 后 enable=0", "counter_out 保持，overflow_out 保持 1"),
        ),
    ),
    "flip_flop": Benchmark(
        name="flip_flop",
        module="tff",
        fixed_file="tff.v",
        summary="T 触发器：低有效同步复位 rstn，t=1 时输出翻转，t=0 时保持。",
        clocking="单时钟 clk，上升沿更新 q",
        reset_strategy="同步低有效复位（rstn=0 的时钟沿清零）",
        ports=(
            Port("clk", "input", 1, "时钟"),
            Port("rstn", "input", 1, "同步低有效复位"),
            Port("t", "input", 1, "翻转使能"),
            Port("q", "output", 1, "当前状态"),
        ),
        requirements=(
            ("FR-001", "rstn=0 的时钟沿后 q=0（复位优先于 t）。"),
            ("FR-002", "rstn=1 且 t=1 时 q 在每拍翻转。"),
            ("FR-003", "rstn=1 且 t=0 时 q 保持原值。"),
            ("FR-004", "复位极性为低有效，不得反相。"),
            ("FR-005", "q 为单比特寄存器输出，无其他状态输出。"),
        ),
        corners=(
            ("CC-001", "q=0 且 t=1", "下一拍 q=1"),
            ("CC-002", "rstn=0 且 t=1 同拍", "下一拍 q=0（复位获胜）"),
            ("CC-003", "连续 4 拍 t=1", "q 依次为 1,0,1,0（回到原值）"),
        ),
    ),
    "fsm_full": Benchmark(
        name="fsm_full",
        module="fsm_full",
        fixed_file="fsm_full.v",
        summary="4 通道固定优先级仲裁 FSM：IDLE 按 req_0..3 优先级授权，grant 由旧状态译码。",
        clocking="单时钟 clock，上升沿更新 state 与 gnt_*",
        reset_strategy="同步高有效复位（reset=1 的时钟沿回 IDLE 并清空 grant）",
        ports=(
            Port("clock", "input", 1, "时钟"),
            Port("reset", "input", 1, "同步高有效复位"),
            Port("req_0", "input", 1, "通道 0 请求（最高优先级）"),
            Port("req_1", "input", 1, "通道 1 请求"),
            Port("req_2", "input", 1, "通道 2 请求"),
            Port("req_3", "input", 1, "通道 3 请求（最低优先级）"),
            Port("gnt_0", "output", 1, "通道 0 授权"),
            Port("gnt_1", "output", 1, "通道 1 授权"),
            Port("gnt_2", "output", 1, "通道 2 授权"),
            Port("gnt_3", "output", 1, "通道 3 授权"),
        ),
        requirements=(
            ("FR-001", "reset=1 的时钟沿后 state=IDLE，gnt_0..gnt_3 全部为 0。"),
            ("FR-002", "IDLE 下按 req_0 > req_1 > req_2 > req_3 的固定优先级选择下一状态。"),
            ("FR-003", "GNTn 状态在 req_n 保持为 1 时保持；req_n 撤销后回 IDLE。"),
            ("FR-004", "gnt_* 是寄存器、由上一拍 state 译码，因此比请求晚一拍有效。"),
            ("FR-005", "任意时刻最多一个 gnt_* 为 1（一热），且不得授权已撤销的请求。"),
        ),
        corners=(
            ("CC-001", "四个 req 同时为 1", "授权 gnt_0（最高优先级）"),
            ("CC-002", "仅 req_3=1", "授权 gnt_3（低优先级通道仍可达）"),
            ("CC-003", "授权后撤销请求", "gnt 再保持一拍后清零，之后可重新授权"),
        ),
    ),
    "lshift_reg": Benchmark(
        name="lshift_reg",
        module="lshift_reg",
        fixed_file="lshift_reg.v",
        summary="8 位循环左移寄存器：低有效同步复位，load_en 时装入，否则最高位回流到最低位。",
        clocking="单时钟 clk，上升沿更新 op",
        reset_strategy="同步低有效复位（rstn=0 的时钟沿清零）",
        ports=(
            Port("clk", "input", 1, "时钟"),
            Port("rstn", "input", 1, "同步低有效复位"),
            Port("load_val", "input", 8, "装入值"),
            Port("load_en", "input", 1, "装入使能"),
            Port("op", "output", 8, "当前寄存器值"),
        ),
        requirements=(
            ("FR-001", "rstn=0 的时钟沿后 op=0（复位优先于 load_en）。"),
            ("FR-002", "rstn=1 且 load_en=1 时 op 在下一拍等于 load_val。"),
            ("FR-003", "rstn=1 且 load_en=0 时 op 左移一位，原 op[7] 回填到 op[0]（循环移位）。"),
            ("FR-004", "load_en=0 时改变 load_val 不得影响 op。"),
            ("FR-005", "连续 8 次移位后 op 回到原值。"),
        ),
        corners=(
            ("CC-001", "op=0x81 且 load_en=0", "下一拍 op=0x03（最高位回流）"),
            ("CC-002", "rstn=0 且 load_en=1 同拍", "下一拍 op=0（复位获胜）"),
            ("CC-003", "op=0x0F 连续移位 8 拍", "依次 0x1E,0x3C,0x78,0xF0,0xE1,0xC3,0x87,0x0F"),
        ),
    ),
    "mux_4_1": Benchmark(
        name="mux_4_1",
        module="mux_4to1_case",
        fixed_file="mux_4_1.v",
        summary="4 选 1 组合数据选择器，sel 0..3 分别选 a/b/c/d，输出 4 位。",
        clocking="无时钟（纯组合逻辑）",
        reset_strategy="无复位（纯组合逻辑）",
        ports=(
            Port("a", "input", 4, "第 0 路输入"),
            Port("b", "input", 4, "第 1 路输入"),
            Port("c", "input", 4, "第 2 路输入"),
            Port("d", "input", 4, "第 3 路输入"),
            Port("sel", "input", 2, "选择信号"),
            Port("out", "output", 4, "选中的输入"),
        ),
        requirements=(
            ("FR-001", "out 恒等于 {d,c,b,a}[sel]，即 sel=0→a、1→b、2→c、3→d。"),
            ("FR-002", "out 位宽为 4 位，与所选输入一致，不得截断或扩展。"),
            ("FR-003", "纯组合：sel 或任一输入变化后输出立即反映（无时钟、无锁存）。"),
            ("FR-004", "未选中输入的变化不得影响 out。"),
            ("FR-005", "sel 四位编码全部覆盖，不得出现未定义分支或默认错值。"),
        ),
        corners=(
            ("CC-001", "sel=0", "out=a"),
            ("CC-002", "sel=3", "out=d"),
            ("CC-003", "未选中输入翻转", "out 不变"),
        ),
    ),
}


@dataclass(frozen=True)
class Variant:
    """一个缺陷变体（buggy 文件）。"""

    benchmark: str
    variant: str
    buggy_file: str
    defect_class: str
    note: str


#: 本轮适配的 20 题（6 个 benchmark × 3..4 个变体）
VARIANTS: tuple[Variant, ...] = (
    # decoder_3_to_8
    Variant("decoder_3_to_8", "buggy_num", "decoder_3_to_8_buggy_num.v",
            "output_pattern", "Y0 分支常数少 1 位（8'b1111_1110 → 8'b1111_1111）"),
    Variant("decoder_3_to_8", "buggy_var", "decoder_3_to_8_buggy_var.v",
            "address_decode", "拼接写成 {en,A,B,en}，C 被丢弃"),
    Variant("decoder_3_to_8", "wadden_buggy1",
            "decoder_3_to_8_wadden_buggy1.v", "output_pattern",
            "地址 010 分支被复制成 100 的值，默认分支改成 8'b0111_1111"),
    Variant("decoder_3_to_8", "wadden_buggy2",
            "decoder_3_to_8_wadden_buggy2.v", "literal_width",
            "所有 8 位字面量少写一位，被零扩展后输出模式全错"),
    # first_counter_overflow
    Variant("first_counter_overflow", "buggy_counter",
            "first_counter_buggy_counter.v", "counter_increment",
            "每拍 +2 且 overflow 判定改成 >=1110"),
    Variant("first_counter_overflow", "buggy_overflow",
            "first_counter_buggy_overflow.v", "overflow_polarity",
            "overflow_out 置位写成 1'b0"),
    Variant("first_counter_overflow", "wadden_buggy1",
            "first_counter_overflow_wadden_buggy1.v", "clock_edge",
            "敏感列表从 posedge clk 退化成 clk（双沿触发）"),
    Variant("first_counter_overflow", "wadden_buggy2",
            "first_counter_overflow_wadden_buggy2.v", "reset_priority",
            "计满判定改成 else-if，仅在未计数时检查"),
    # flip_flop
    Variant("flip_flop", "wadden_buggy1", "tff_wadden_buggy1.v",
            "reset_polarity", "复位条件 if(!rstn) 写成 if(rstn)（极性反相）"),
    Variant("flip_flop", "wadden_buggy2", "tff_wadden_buggy2.v",
            "tff_behavior", "t=1 分支与 t=0 分支互换（翻转与保持对调）"),
    # fsm_full
    Variant("fsm_full", "buggy_num", "fsm_full_buggy_num.v",
            "priority_condition", "GNT0 的退出条件 req_0==1'b0 写成 1'b1"),
    Variant("fsm_full", "ssscrazy_buggy1", "fsm_full_ssscrazy_buggy1.v",
            "sensitivity_omit", "组合 always 敏感列表漏掉 state"),
    Variant("fsm_full", "wadden_buggy1", "fsm_full_wadden_buggy1.v",
            "missing_branch", "GNT3 的输出赋值整块被注释"),
    # lshift_reg
    Variant("lshift_reg", "buggy_num", "lshift_reg_buggy_num.v",
            "loop_bounds", "移位循环从 i=2 开始，低两位不参与移位"),
    Variant("lshift_reg", "buggy_var", "lshift_reg_buggy_var.v",
            "load_condition", "装入条件 if(load_en) 写成 if(rstn)"),
    Variant("lshift_reg", "kgoliya_buggy1", "lshift_reg_kgoliya_buggy1.v",
            "clock_edge", "时钟沿从 posedge 改成 negedge"),
    Variant("lshift_reg", "wadden_buggy2", "lshift_reg_wadden_buggy2.v",
            "reset_polarity", "复位条件 if(!rstn) 写成 if(rstn)"),
    # mux_4_1
    Variant("mux_4_1", "buggy_var", "mux_4_1_buggy_var.v",
            "case_branch", "sel=2'b01 分支输出接到 a 而不是 b"),
    Variant("mux_4_1", "kgoliya_buggy1", "mux_4_1_kgoliya_buggy1.v",
            "port_width", "out 端口被声明成 1 位（位宽截断）"),
    Variant("mux_4_1", "wadden_buggy1", "mux_4_1_wadden_buggy1.v",
            "case_branch", "三条 case 分支都写成 2'b00，b/c/d 不可达"),
)


@dataclass(frozen=True)
class Skipped:
    """未适配的变体/目录及原因。"""

    benchmark: str
    variant: str
    reason: str
    category: str  # compile_error / multi_bug / equivalent / quota


SKIPPED: tuple[Skipped, ...] = (
    Skipped("decoder_3_to_8", "kgoliya_buggy1", "assign 后接非阻塞 <=（语法非法），"
            "Verilator 直接编译失败，得不到\"仿真失败的缺陷样本\"", "compile_error"),
    Skipped("decoder_3_to_8", "super_buggy", "单文件 12 处独立改动，超出单缺陷样本口径",
            "multi_bug"),
    Skipped("first_counter_overflow", "buggy_all", "同时含 counter 与 overflow 两处缺陷",
            "multi_bug"),
    Skipped("first_counter_overflow", "kgoliya_buggy1", "只注释掉复位分支赋值，与 "
            "buggy_counter / wadden 系列语义重叠；20 题配额内优先保留不重复的缺陷类别",
            "quota"),
    Skipped("fsm_full", "buggy_var", "next_state 默认值从 IDLE 改成 GNT1，与 buggy_num "
            "同属优先级/次态缺陷；配额内保留 buggy_num", "quota"),
    Skipped("fsm_full", "ssscrazy_buggy2", "组合块改成阻塞赋值且与 ssscrazy_buggy1 同族，"
            "配额内保留敏感列表漏项这一更典型样本", "quota"),
    Skipped("fsm_full", "super_buggy", "单文件多处独立改动，超出单缺陷样本口径",
            "multi_bug"),
    Skipped("fsm_full", "wadden_buggy2", "删除 default 分支；由于 next_state 已在块首初始化"
            "为 0，删除后行为不变（预期等价）", "equivalent"),
    Skipped("lshift_reg", "wadden_buggy1", "非阻塞改阻塞赋值，与 wadden_buggy2 同族；"
            "配额内保留复位极性更直接的样本", "quota"),
    Skipped("mux_4_1", "wadden_buggy2", "2'b 改成 2'h，两者数值等价，预期不可检出",
            "equivalent"),
    Skipped("opencores", "*", "含 i2c/pairing/reed_solomon_decoder/sha3 等 95 个 .v，"
            "测试台依赖 iverilog 专有特性与外部 testbench 结构，整目录不适配",
            "compile_error"),
    Skipped("sdram_controller", "*", "含 67 个 csrc/archive.* 归档文件与 iverilog 专有"
            "testbench，整目录不适配", "compile_error"),
)


@dataclass(frozen=True)
class Case:
    """一个适配后的题（= examples/<design>/ 目录）。"""

    case_id: str
    design: str
    benchmark: str
    module: str
    variant: str
    defect_class: str
    note: str
    buggy_file: str
    fixed_file: str
    visible_tests: int
    hidden_tests: int

    @property
    def example_dir(self) -> Path:
        return BENCH_DIR.parents[1] / "examples" / self.design

    @property
    def visible_rel(self) -> str:
        return f"verification/{self.design}_test.py"

    @property
    def hidden_rel(self) -> str:
        return f"verification_hidden/{self.design}_hidden_test.py"


def build_cases() -> tuple[Case, ...]:
    cases = []
    for variant in VARIANTS:
        bench = BENCHMARKS[variant.benchmark]
        design = f"cirfix_{variant.benchmark}_{variant.variant}"
        cases.append(
            Case(
                case_id=f"{variant.benchmark}__{variant.variant}",
                design=design,
                benchmark=variant.benchmark,
                module=bench.module,
                variant=variant.variant,
                defect_class=variant.defect_class,
                note=variant.note,
                buggy_file=variant.buggy_file,
                fixed_file=bench.fixed_file,
                visible_tests=bench.visible_tests,
                hidden_tests=bench.hidden_tests,
            )
        )
    return tuple(cases)


CASES: tuple[Case, ...] = build_cases()
