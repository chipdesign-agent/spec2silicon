"""Phase 12 后端报告合同：只认 OpenROAD 26Q4 + KLayout 0.30 的真实输出文本。

fixture 全部是 run-20261213T130404Z-b96a1d1e09ef42b298809a4f010407a8 的原样副本，
未经手工编辑；用例锁定「数字只能来自工具报告、读不到就不出数」这条红线。
"""
from __future__ import annotations

from pathlib import Path

import pytest

from app.errors import ConfigurationError
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.evidence import artifact_file
from app.tools.eda.openroad import STEPS, BackendReport, parse_backend_reports

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "backend" / "openroad-26Q4"
PDK = "ihp-sg13g2"
REPORTS = ("report_flow.rpt", "report_area.rpt", "report_wns.rpt", "report_router.rpt",
           "report_checks.rpt", "report_gds.rpt")
#: checkpoint/write_def/streamout 的产物；本用例只校报告文本，占位即可。
OUTPUTS = ("floorplan.odb", "place.odb", "cts.odb", "route.odb", "design.def", "design.gds")


def stage(tmp_path: Path, *, replace: dict[str, str] | None = None,
          drop: tuple[str, ...] = ()) -> tuple[ArtifactStore, dict]:
    root = tmp_path / "ws"
    root.mkdir(parents=True)
    for name in (*REPORTS, *OUTPUTS):
        if name in drop:
            continue
        text = (replace or {}).pop(name, None)
        if text is None:
            text = (FIXTURES / name).read_text("utf-8") if name in REPORTS else "placeholder\n"
        (root / name).write_text(text, encoding="utf-8", newline="\n")
    assert not replace, f"fixture 里没有这些报告：{sorted(replace)}"
    store = ArtifactStore(tmp_path / "store")
    names = [name for name in (*REPORTS, *OUTPUTS) if name not in drop]
    return store, {name: artifact_file(store, "run-p12-contract", root, name) for name in names}


def test_real_reports_yield_exactly_the_tool_numbers(tmp_path: Path) -> None:
    store, refs = stage(tmp_path)
    metrics = parse_backend_reports(store, refs, expected_pdk=PDK, complete=True)

    assert metrics["area_um2"] == 12940.0
    assert metrics["wns_ns"] == 6.632308
    assert metrics["drc_violations"] == 0
    assert metrics["pdk"] == PDK
    assert tuple(metrics["flow_steps"]) == STEPS

    ev = metrics["evidence"]
    # report_design_area 落盘在 report_area.rpt 第 1 行（`>` 重定向在 26Q4 对它无效）。
    assert ev["area_um2"].line == 1
    assert ev["area_um2"].text == "Design area 12940 um^2 33% utilization."
    # report_worst_slack -max 的真实文本带 max 限定词。
    assert ev["wns_ns"].line == 1
    assert ev["wns_ns"].text == "worst slack max 6.632308"
    assert ev["signoff"].text == "SIGNOFF false"
    assert ev["time_unit"].text == "TIME_UNIT ns"


def test_drc_violations_come_from_the_final_router_iteration(tmp_path: Path) -> None:
    """TritonRoute 每轮都印一次 violations；必须取最后一轮收敛值，不得取最小/首个。"""
    store, refs = stage(tmp_path)
    lines = FIXTURES.joinpath("report_router.rpt").read_text("utf-8").splitlines()
    converging = [i for i, line in enumerate(lines) if "Number of violations" in line]
    assert len(converging) > 1, "真实 router 日志应包含多轮 violations"

    metrics = parse_backend_reports(store, refs, expected_pdk=PDK, complete=True)
    assert metrics["evidence"]["drc_violations"].line == converging[-1] + 1
    assert metrics["drc_violations"] == 0

    store2, refs2 = stage(tmp_path / "regress", replace={
        "report_router.rpt": "\n".join(lines + ["[INFO DRT-0199]   Number of violations = 155.",
                                                ""]),
    })
    late = parse_backend_reports(store2, refs2, expected_pdk=PDK, complete=True)
    assert late["drc_violations"] == 155


def test_ambiguous_slack_lines_are_rejected(tmp_path: Path) -> None:
    store, refs = stage(tmp_path, replace={
        "report_wns.rpt": "worst slack max 6.632308\nworst slack max 1.000000\n",
    })
    with pytest.raises(ConfigurationError, match="歧义"):
        parse_backend_reports(store, refs, expected_pdk=PDK, complete=True)


@pytest.mark.parametrize("drop", [
    pytest.param(("report_area.rpt",), id="area"),
    pytest.param(("report_wns.rpt",), id="wns"),
    pytest.param(("report_router.rpt",), id="drc"),
    pytest.param(("report_checks.rpt",), id="checks"),
])
def test_missing_report_never_falls_back_to_zero(tmp_path: Path, drop: tuple[str, ...]) -> None:
    store, refs = stage(tmp_path, drop=drop)
    with pytest.raises(ConfigurationError, match="缺少完成标记、指标或证据"):
        parse_backend_reports(store, refs, expected_pdk=PDK, complete=True)


def test_slack_without_time_unit_source_is_refused(tmp_path: Path) -> None:
    """ns 单位来源在 report_flow.rpt 里；它一丢，wns 数值就不许再出。"""
    store, refs = stage(tmp_path, drop=("report_flow.rpt", "report_gds.rpt"))
    with pytest.raises(ConfigurationError, match="缺少 ns 单位来源"):
        parse_backend_reports(store, refs, expected_pdk=PDK, complete=True)


def test_unreadable_area_text_is_not_interpreted(tmp_path: Path) -> None:
    """面积行缺单位时，不能凭 `Design area 12940` 就出数。"""
    store, refs = stage(tmp_path, replace={"report_area.rpt": "Design area 12940\n"})
    with pytest.raises(ConfigurationError, match="缺少完成标记、指标或证据"):
        parse_backend_reports(store, refs, expected_pdk=PDK, complete=True)


def test_step_marker_without_output_is_rejected(tmp_path: Path) -> None:
    store, refs = stage(tmp_path, drop=("design.gds",))
    with pytest.raises(ConfigurationError, match="产物缺失"):
        parse_backend_reports(store, refs, expected_pdk=PDK, complete=True)


def test_reordered_step_markers_are_rejected(tmp_path: Path) -> None:
    real = FIXTURES.joinpath("report_flow.rpt").read_text("utf-8")
    swapped = real.replace("STEP place COMPLETE\nSTEP cts COMPLETE",
                           "STEP cts COMPLETE\nSTEP place COMPLETE")
    assert swapped != real
    store, refs = stage(tmp_path, replace={"report_flow.rpt": swapped})
    with pytest.raises(ConfigurationError, match="乱序"):
        parse_backend_reports(store, refs, expected_pdk=PDK, complete=True)


def test_signoff_claim_is_not_accepted(tmp_path: Path) -> None:
    """报告自称 SIGNOFF true 时拿不到 signoff 证据，链路直接失败而不是继续出数。"""
    real = FIXTURES.joinpath("report_flow.rpt").read_text("utf-8")
    store, refs = stage(tmp_path, replace={"report_flow.rpt": real.replace(
        "SIGNOFF false", "SIGNOFF true", 1)})
    with pytest.raises(ConfigurationError, match="缺少完成标记、指标或证据"):
        parse_backend_reports(store, refs, expected_pdk=PDK, complete=True)


def test_pdk_mismatch_is_rejected(tmp_path: Path) -> None:
    store, refs = stage(tmp_path)
    with pytest.raises(ConfigurationError, match="PDK 报告与输入不一致"):
        parse_backend_reports(store, refs, expected_pdk="sky130", complete=True)


def test_unfinished_run_emits_no_numbers(tmp_path: Path) -> None:
    """§12.4 项 7：链路没跑完时，即便报告里已有数字也不得进 BackendReport。"""
    store, refs = stage(tmp_path, drop=("report_gds.rpt", "design.gds"))
    metrics = parse_backend_reports(store, refs, expected_pdk=PDK, complete=False)
    assert tuple(metrics["flow_steps"]) == STEPS[:-1]
    assert metrics["pdk"] == PDK
    for field in ("area_um2", "wns_ns", "drc_violations"):
        assert field not in metrics, f"未完成的后端不得输出 {field}"
        assert field not in metrics["evidence"]


def test_failed_backend_keeps_raw_reports_but_not_metrics(tmp_path: Path) -> None:
    """把成功跑出来的 report_area.rpt 接到一次失败的链路上，数值也必须是空。"""
    store, refs = stage(tmp_path)
    report = BackendReport(
        status="UNSUPPORTED", run_id="run-p12-contract", isolation="docker",
        reason="OpenROAD/PDK/输入组合被工具拒绝",
        artifacts=refs, **parse_backend_reports(store, refs, expected_pdk=PDK, complete=False),
    )
    assert report.area_um2 is None and report.wns_ns is None
    assert report.drc_violations is None
    assert not ({"area_um2", "wns_ns", "drc_violations"} & set(report.evidence))
    assert report.signoff is False and report.simulation_pass is False
    # 原始产物仍然可归档、可校验，供人工定位失败。
    assert set(refs) <= set(report.artifacts)
    assert store.verify(refs["report_area.rpt"]) is None
