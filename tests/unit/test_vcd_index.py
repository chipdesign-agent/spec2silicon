"""服务端 VCD 索引与窗口取样。

真实基线：``tests/fixtures/vcd/verilator-5.050/fifo_dump.vcd``（Verilator 5.050 的
``VerilatedVcd`` 产物，provenance 记录 artifact 摘要）。合成样本只补真实产物里没有
的写法：``x``/``z``/实数、``$var`` 随行初始值、无跳变信号、``1 ns`` 带空格单位。
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from app.errors import WaveformError
from app.tools.eda import vcd_index
from app.tools.eda.vcd_index import MAX_POINTS, index_waveform, sample_waveform

FIXTURES = Path(__file__).parents[1] / "fixtures/vcd/verilator-5.050"

#: 合成样本：声明 5 个信号，其中 & 从不跳变、) 只有随行初始值。
SYNTH = b"""\
$version synthetic $end
$timescale 1 ns $end
 $scope module tb $end
  $var wire 1 ! a 0 $end
  $var wire 4 " bus [3:0] $end
  $var real - % temp r1.5 $end
  $var parameter - & K $end
  $var wire 1 ) en 1 $end
 $upscope $end
$enddefinitions $end
#0
b0010 "
#10
x!
bz01 "
r-3.25e1 %
#20
z!
#30
1!
"""

#: 合成样本里可直接复用的头部（``$enddefinitions`` 之前）。
_HEAD = "$var wire 1 ! a $end\n"


def _wave(header: str, body: str) -> bytes:
    """拼一个头部/数据段都闭合的最小波形。"""
    return (header + "$enddefinitions $end\n" + body).encode("utf-8")


@pytest.fixture(scope="module")
def real():
    """校验夹具字节与 provenance 一致后返回索引结果。"""
    raw = (FIXTURES / "fifo_dump.vcd").read_bytes()
    prov = json.loads((FIXTURES / "provenance.json").read_text(encoding="utf-8"))
    digest = hashlib.sha256(raw).hexdigest()
    assert digest == prov["files"]["fifo_dump.vcd"]
    assert prov["artifact_checksum"] == f"sha256:{digest}"
    assert prov["exit_code"] == 0
    assert prov["verilator_version"].startswith("Verilator 5.050")
    return raw, index_waveform(raw)


def test_real_fixture_header_and_timescale(real):
    _, idx = real
    assert idx.header.scopes == 2
    assert len(idx.header.signals) == 41
    assert idx.signals_truncated is False
    # $timescale 1ps 原样保留，并按声明换算到飞秒。
    assert idx.header.timescale == "1ps"
    assert idx.header.time_unit == "ps"
    assert idx.header.time_unit_fs == 1000
    by_path = {signal.path: signal for signal in idx.header.signals}
    assert set(by_path) >= {"$rootio.clk", "fifo.clk", "fifo.mem[0]", "fifo.count"}
    assert by_path["$rootio.din"].width == 8
    assert by_path["$rootio.din"].array_range == "[7:0]"
    assert by_path["$rootio.din"].initial is None
    assert by_path["fifo.count"].width == 5
    # 参数在 Verilator 里也是 wire，带 [31:0] 范围而不是无位宽。
    assert by_path["fifo.DATA_WIDTH"].width == 32
    assert by_path["fifo.DATA_WIDTH"].array_range == "[31:0]"


def test_real_fixture_change_accounting_is_exact(real):
    raw, idx = real
    lines = raw.decode("utf-8").splitlines()
    assert idx.first_time == 0
    assert idx.last_time == 7980006
    assert idx.change_count == sum(signal.changes for signal in idx.header.signals)
    assert len([row for row in lines if row.startswith("#")]) == 1598
    # 每个声明信号都真的跳过——出现 never_changed 说明口径错了。
    assert idx.never_changed == ()
    by_path = {signal.path: signal for signal in idx.header.signals}
    assert by_path["$rootio.clk"].changes == 1591
    assert by_path["fifo.clk"].changes == 1591
    assert by_path["fifo.empty"].changes == 19


def test_real_fixture_full_window_matches_index(real):
    raw, idx = real
    full = sample_waveform(raw, start_time=idx.first_time, end_time=idx.last_time)
    assert full.total_points == idx.change_count
    assert len(full.points) == idx.change_count
    assert full.truncated is False
    assert full.points[0].time == 0
    assert full.points[-1].time == idx.last_time
    # start_time=0 之前没有任何字节，全部报 unknown，不补 0。
    assert {sample.source for sample in full.starts} == {"unknown"}
    assert all(sample.value is None for sample in full.starts)


def test_real_fixture_window_start_state_comes_from_stream(real):
    raw, idx = real
    half = idx.last_time // 2
    win = sample_waveform(raw, start_time=half, end_time=idx.last_time)
    assert win.total_points == 4733
    assert len(win.points) == 4733
    assert all(point.time >= half for point in win.points)
    assert {sample.source for sample in win.starts} == {"stream"}
    clk = next(sample for sample in win.starts if sample.symbol == '"')
    assert (clk.value, clk.radix) == ("0", "single")
    assert clk.last_time == 3985006 < half
    din = next(sample for sample in win.starts if sample.symbol == "&")
    assert (din.value, din.radix) == ("11111011", "binary")


def test_real_fixture_point_budget_truncates_without_losing_total(real):
    raw, idx = real
    win = sample_waveform(raw, start_time=0, end_time=idx.last_time, max_points=100)
    assert len(win.points) == 100
    assert win.total_points == idx.change_count
    assert win.truncated is True
    # 收窄窗口后必须能拿到不超过预算的完整区间。
    tight = sample_waveform(raw, start_time=0, end_time=10000)
    assert tight.total_points == 54
    assert tight.truncated is False


def test_real_fixture_symbol_subset(real):
    raw, _ = real
    clk, rst = '"', "#"
    win = sample_waveform(raw, start_time=0, end_time=100000, symbols=(clk, rst))
    assert {point.symbol for point in win.points} <= {clk, rst}
    assert len(win.starts) == 2
    full = sample_waveform(raw, start_time=0, end_time=100000)
    assert win.total_points < full.total_points


def test_synthetic_header_paths_and_initials():
    idx = index_waveform(SYNTH)
    assert idx.header.scopes == 1
    assert idx.header.timescale == "1 ns"
    assert idx.header.time_unit == "ns"
    assert idx.header.time_unit_fs == 10**6
    by_symbol = {signal.symbol: signal for signal in idx.header.signals}
    assert by_symbol["!"].path == "tb.a"
    assert by_symbol["!"].initial == "0"
    assert by_symbol["%"].kind == "real"
    assert by_symbol["%"].width is None
    assert by_symbol["%"].initial == "r1.5"
    assert by_symbol["&"].kind == "parameter"
    assert by_symbol["&"].width is None
    assert by_symbol["&"].initial is None


def test_synthetic_change_counts_and_never_changed():
    idx = index_waveform(SYNTH)
    assert idx.change_count == 6
    assert idx.first_time == 0
    assert idx.last_time == 30
    assert idx.never_changed == ("&", ")")
    by_symbol = {signal.symbol: signal for signal in idx.header.signals}
    assert by_symbol["!"].changes == 3
    assert by_symbol['"'].changes == 2
    assert by_symbol["%"].changes == 1
    assert by_symbol["&"].changes == 0


def test_synthetic_window_radix_and_start_sources():
    win = sample_waveform(SYNTH, start_time=15, end_time=25)
    assert [(point.time, point.symbol, point.value, point.radix) for point in win.points] == [(20, "!", "z", "single")]
    assert win.total_points == 1
    assert win.truncated is False
    starts = {sample.symbol: sample for sample in win.starts}
    assert starts["!"].source == "stream"
    assert (starts["!"].value, starts["!"].radix, starts["!"].last_time) == ("x", "single", 10)
    assert starts['"'].source == "stream"
    assert (starts['"'].value, starts['"'].radix) == ("z01", "binary")
    assert starts["%"].source == "stream"
    assert (starts["%"].value, starts["%"].radix) == ("-3.25e1", "real")
    # 只有随行初始值的信号标 header；什么都没有的标 unknown，不补 0。
    assert (starts["&"].source, starts["&"].value) == ("unknown", None)
    assert (starts[")"].source, starts[")"].value, starts[")"].radix) == ("header", "1", "single")


def test_synthetic_window_at_time_zero_has_no_prior_state():
    win = sample_waveform(SYNTH, start_time=0, end_time=30)
    assert win.total_points == 6
    starts = {sample.symbol: sample for sample in win.starts}
    assert starts["!"].source == "header"
    assert starts["!"].value == "0"
    assert starts["&"].source == "unknown"


def test_header_only_waveform_reports_empty_not_fake():
    """只有头部、没有跳变：0 个点 + None 时间范围，不伪造 first/last。"""
    payload = _wave(_HEAD, "")
    idx = index_waveform(payload)
    assert idx.change_count == 0
    assert idx.first_time is None
    assert idx.last_time is None
    assert idx.never_changed == ("!",)
    win = sample_waveform(payload, start_time=0, end_time=100)
    assert win.points == ()
    assert win.total_points == 0
    assert win.truncated is False
    assert [(s.symbol, s.source) for s in win.starts] == [("!", "unknown")]


def test_empty_and_oversized_input_rejected(monkeypatch):
    with pytest.raises(WaveformError, match="预算"):
        index_waveform(b"")
    monkeypatch.setattr(vcd_index, "MAX_INDEX_BYTES", 8)
    with pytest.raises(WaveformError, match="预算"):
        index_waveform(SYNTH)


def test_signal_budget_marks_truncation(monkeypatch):
    monkeypatch.setattr(vcd_index, "MAX_SIGNALS", 5)
    idx = index_waveform(SYNTH)
    assert len(idx.header.signals) == 5
    assert idx.signals_truncated is True
    monkeypatch.setattr(vcd_index, "MAX_SIGNALS", 4)
    with pytest.raises(WaveformError, match="信号数量"):
        index_waveform(SYNTH)


def test_scope_budget_rejected(monkeypatch):
    monkeypatch.setattr(vcd_index, "MAX_SCOPES", 2)
    nested = (
        "$scope module a $end\n$scope module b $end\n$scope module c $end\n"
        "$var wire 1 ! x $end\n$upscope $end\n$upscope $end\n$upscope $end\n"
    )
    with pytest.raises(WaveformError, match="作用域数量"):
        index_waveform(_wave(nested, "#0\n0!\n"))


BODY_CASES = [
    (_wave("", "#0\n0!\n"), r"没有声明任何"),
    (_wave(_HEAD, "#5\n0!\n#3\n1!\n"), r"时间回退"),
    (_wave(_HEAD, "0!\n"), r"第一个 # 时间戳之前"),
    (_wave(_HEAD, '#5\n0"\n'), r"未声明的标识符"),
    (_wave('$var wire 4 " bus $end\n', '#5\nb0102 "\n'), r"非法字符"),
    (_wave("$var real - % t $end\n", "#5\nr1.2.3 %\n"), r"实数跳变写法"),
    (_wave(_HEAD, "#5\n5!\n"), r"不支持的波形值写法"),
    (_wave(_HEAD, "#a\n"), r"时间戳不是非负整数"),
    (_wave(_HEAD, "$dumpvars\n#0\n0!\n"), r"未支持的块"),
]


@pytest.mark.parametrize("payload,message", BODY_CASES, ids=[case[1] for case in BODY_CASES])
def test_malformed_body_rejected(payload, message):
    with pytest.raises(WaveformError, match=message):
        index_waveform(payload)


def test_malformed_split_rejected():
    with pytest.raises(WaveformError, match=r"缺少 \$enddefinitions"):
        index_waveform(b"$var wire 1 ! a $end\n")
    with pytest.raises(WaveformError, match=r"未以 \$end 结束"):
        index_waveform(b"$var wire 1 ! a $end\n$enddefinitions\n#0\n0!\n")
    with pytest.raises(WaveformError, match="多个"):
        index_waveform(_wave(_HEAD, "#0\n0!\n") + b"$enddefinitions $end\n")


HEADER_CASES = [
    ("$var wire 1 ! a\n", r"缺少 \$end"),
    ("$var wire 1 ! a $end\n$var wire 2 ! b $end\n", r"别名声明不一致"),
    ("$var wire 0 ! a $end\n", r"位宽为零"),
    ("$var wire # ! a $end\n", r"缺少位宽"),
    ("$var wire q ! a $end\n", r"位宽不是整数"),
    ("$var memory 8 ! a $end\n", r"不支持的 \$var 类型"),
    ("$scope module tb $end\n$var wire 1 \u5f88 ! a $end\n", r"标识符非法"),
    ("$var wire 1 $end a $end\n", r"标识符非法"),
    ("$scope task tb $end\n$var wire 1 ! a $end\n", r"只支持 module"),
    ("$scope module " + "n" * 300 + " $end\n$var wire 1 ! a $end\n", r"作用域名"),
    ("$upscope $end\n$var wire 1 ! a $end\n", r"没有配对的"),
    ("$scope module tb $end\n$var wire 1 ! a $end\n", r"没有配对的 \$upscope"),
    ("$dumpports $end\n$var wire 1 ! a $end\n", r"未知关键字"),
    ("$var wire 1 ! a [0] junk $end\n", r"初始值写法"),
    ("$var wire 1 ! $end $end\n", r"与关键字冲突"),
    ("$timescale 1 ps $end\n$timescale 10 ps $end\n$var wire 1 ! a $end\n", r"多个"),
    ("$timescale $end\n$var wire 1 ! a $end\n", r"写法无法识别"),
]


@pytest.mark.parametrize("header,message", HEADER_CASES, ids=[case[1] for case in HEADER_CASES])
def test_malformed_header_rejected(header, message):
    with pytest.raises(WaveformError, match=message) as state:
        index_waveform((header + "$enddefinitions $end\n#0\n0!\n").encode("utf-8"))
    assert state.value.code == "WAVEFORM_INVALID"


def test_vcd_alias_declarations_share_one_identifier() -> None:
    raw = _wave(
        "$var wire 1 ! first $end\n$var reg 1 ! second $end\n",
        "#0\n0!\n#1\n1!\n",
    )

    index = index_waveform(raw)

    assert [(signal.path, signal.symbol, signal.changes) for signal in index.header.signals] == [
        ("first", "!", 2),
        ("second", "!", 2),
    ]
    window = sample_waveform(raw, start_time=0, end_time=1, symbols=("!",))
    assert [(change.time, change.value) for change in window.points] == [(0, "0"), (1, "1")]


def test_timescale_is_never_assumed():
    # 认不出的单位保持 None，不退回 1ns，也不按周期反推。
    odd = index_waveform(_wave("$timescale 1 foo $end\n" + _HEAD, "#0\n0!\n"))
    assert odd.header.timescale == "1 foo"
    assert odd.header.time_unit is None
    assert odd.header.time_unit_fs is None
    missing = index_waveform(_wave(_HEAD, "#0\n0!\n"))
    assert missing.header.timescale is None
    assert missing.header.time_unit_fs is None
    # ``$timescale 10 ps`` 的两段写法合法；单位换算按声明而不是猜测。
    two = index_waveform(_wave("$timescale 10 ps $end\n" + _HEAD, "#0\n0!\n"))
    assert two.header.timescale == "10 ps"
    assert two.header.time_unit == "ps"
    assert two.header.time_unit_fs == 10 * 10**3


def test_non_utf8_and_nul_rejected():
    with pytest.raises(WaveformError, match="UTF-8"):
        index_waveform(b"$enddefinitions $end\n\xff\xfe\xfd\n")
    with pytest.raises(WaveformError, match="空字节"):
        index_waveform(b"$enddefinitions $end\x00\n#0\n")


def test_sample_window_arguments_validated(real):
    raw, idx = real
    with pytest.raises(WaveformError, match="区间非法"):
        sample_waveform(raw, start_time=10, end_time=9)
    with pytest.raises(WaveformError, match="区间非法"):
        sample_waveform(raw, start_time=-1, end_time=10)
    with pytest.raises(WaveformError, match="点数预算非法"):
        sample_waveform(raw, start_time=0, end_time=10, max_points=0)
    with pytest.raises(WaveformError, match="点数预算非法"):
        sample_waveform(raw, start_time=0, end_time=10, max_points=MAX_POINTS + 1)
    with pytest.raises(WaveformError, match="标识符重复"):
        sample_waveform(raw, start_time=0, end_time=10, symbols=('"', '"'))
    with pytest.raises(WaveformError, match=r"未在 \$var 段声明"):
        sample_waveform(raw, start_time=0, end_time=10, symbols=("~",))
    # 窗口落在波形之后：0 个点，但起点状态仍然来自真实流。
    after = sample_waveform(raw, start_time=idx.last_time + 1, end_time=idx.last_time + 10)
    assert after.total_points == 0
    assert after.points == ()
    assert after.truncated is False
    assert {sample.source for sample in after.starts} == {"stream"}


def test_single_bit_transition_requires_no_space():
    # ``1 !`` 带空格不是 Verilator 写法，不能被当成成功解析。
    with pytest.raises(WaveformError, match="单比特跳进行格式"):
        index_waveform(_wave(_HEAD, "#0\n1 !\n"))
