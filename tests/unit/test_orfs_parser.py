"""ORFS 报告解析单元测试。

夹具 ``tests/fixtures/orfs/`` 来自 2026-12-09 真实 ORFS sky130hd 执行
（`openroad/orfs:latest`，FIFO 设计），非手写数据：
- ``orfs_6_report.json``  3593 B  sha256=0b5b26df8bff7c2e
- ``orfs_6_finish.rpt``  21826 B  sha256=4105cec4fba46a92
- ``orfs_5_route_drc.rpt``  0 B  sha256=e3b0c44298fc1c14（空文件 = 0 违规）
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.errors import ConfigurationError
from app.tools.eda.orfs import (
    FINAL_ARTIFACTS,
    OrfsPPA,
    OrfsReport,
    parse_orfs_report_json,
    parse_route_drc_report,
    require_complete,
)

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "orfs"


def _real_json() -> str:
    return (FIXTURES / "orfs_6_report.json").read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# 真实报告解析
# ---------------------------------------------------------------------------


class TestParseRealReport:
    def test_parses_without_error(self) -> None:
        ppa = parse_orfs_report_json(_real_json())
        assert isinstance(ppa, OrfsPPA)

    def test_area_metrics(self) -> None:
        ppa = parse_orfs_report_json(_real_json())
        assert ppa.instance_area_um2 == pytest.approx(6795.27)
        assert ppa.core_area_um2 == pytest.approx(14589)
        assert ppa.die_area_um2 == pytest.approx(16040.2)
        assert ppa.utilization == pytest.approx(0.46578)

    def test_count_metrics(self) -> None:
        ppa = parse_orfs_report_json(_real_json())
        # instance_count 含 filler/tap；stdcell_count 不含。
        assert ppa.instance_count == 1795
        assert ppa.stdcell_count == 582
        assert ppa.sequential_count == 149

    def test_timing_metrics(self) -> None:
        ppa = parse_orfs_report_json(_real_json())
        assert ppa.setup_ws_ns == pytest.approx(6.10935)
        assert ppa.setup_tns_ns == pytest.approx(0)
        assert ppa.hold_ws_ns == pytest.approx(0.543765)
        assert ppa.hold_tns_ns == pytest.approx(0)
        assert ppa.fmax_hz == pytest.approx(257027000.0)

    def test_power_metrics(self) -> None:
        ppa = parse_orfs_report_json(_real_json())
        assert ppa.power_total_w == pytest.approx(0.00134123)
        assert ppa.power_internal_w == pytest.approx(0.00104928)
        assert ppa.power_switching_w == pytest.approx(0.000291949)
        assert ppa.power_leakage_w == pytest.approx(2.09563e-09)

    def test_drv_and_flow_counts(self) -> None:
        ppa = parse_orfs_report_json(_real_json())
        assert ppa.setup_violation_count == 0
        assert ppa.hold_violation_count == 0
        assert ppa.flow_error_count == 0
        assert ppa.flow_warning_count == 0

    def test_real_report_is_complete(self) -> None:
        """真实报告满足 complete 语义。"""
        require_complete(parse_orfs_report_json(_real_json()))

    def test_route_drc_real_is_zero(self) -> None:
        """真实 5_route_drc.rpt 为 0 字节 → 0 违规。"""
        text = (FIXTURES / "orfs_5_route_drc.rpt").read_text(encoding="utf-8")
        assert parse_route_drc_report(text) == 0


# ---------------------------------------------------------------------------
# 缺失与非法值（不补零）
# ---------------------------------------------------------------------------


class TestMissingMetrics:
    def test_missing_keys_stay_none(self) -> None:
        """键不存在时字段必须保持 None，不得填 0。"""
        ppa = parse_orfs_report_json(json.dumps({"finish__design__instance__area": 100.0}))
        assert ppa.instance_area_um2 == 100.0
        assert ppa.core_area_um2 is None
        assert ppa.setup_ws_ns is None
        assert ppa.power_total_w is None
        assert ppa.stdcell_count is None

    def test_empty_object_all_none(self) -> None:
        ppa = parse_orfs_report_json("{}")
        assert ppa.instance_area_um2 is None
        assert ppa.setup_ws_ns is None
        assert ppa.fmax_hz is None

    def test_require_complete_rejects_partial(self) -> None:
        ppa = parse_orfs_report_json(json.dumps({"finish__design__instance__area": 100.0}))
        with pytest.raises(ConfigurationError, match="缺少完成必需指标"):
            require_complete(ppa)

    def test_require_complete_lists_missing(self) -> None:
        ppa = parse_orfs_report_json("{}")
        try:
            require_complete(ppa)
        except ConfigurationError as exc:
            # 必须点名缺失字段，便于定位。
            assert "setup_ws_ns" in str(exc)
        else:
            pytest.fail("应当拒绝不完整报告")


class TestInvalidPayloads:
    def test_not_json(self) -> None:
        with pytest.raises(ConfigurationError, match="不是合法 JSON"):
            parse_orfs_report_json("not json at all")

    def test_top_level_not_object(self) -> None:
        with pytest.raises(ConfigurationError, match="顶层必须是对象"):
            parse_orfs_report_json("[1, 2, 3]")

    def test_bool_rejected(self) -> None:
        """JSON true 不能被当成 1 混进计数。"""
        with pytest.raises(ConfigurationError, match="类型非法"):
            parse_orfs_report_json(json.dumps({
                "finish__design__instance__count__stdcell": True,
            }))

    def test_string_value_rejected(self) -> None:
        with pytest.raises(ConfigurationError, match="类型非法"):
            parse_orfs_report_json(json.dumps({
                "finish__design__instance__area": "6795.27",
            }))

    def test_non_finite_rejected(self) -> None:
        with pytest.raises(ConfigurationError, match="非有限值"):
            parse_orfs_report_json('{"finish__design__instance__area": Infinity}')

    def test_negative_area_rejected(self) -> None:
        with pytest.raises(ConfigurationError, match="校验失败"):
            parse_orfs_report_json(json.dumps({
                "finish__design__instance__area": -1.0,
            }))

    def test_utilization_over_one_rejected(self) -> None:
        with pytest.raises(ConfigurationError, match="校验失败"):
            parse_orfs_report_json(json.dumps({
                "finish__design__instance__utilization": 1.5,
            }))

    def test_fractional_count_rejected(self) -> None:
        with pytest.raises(ConfigurationError, match="不是整数"):
            parse_orfs_report_json(json.dumps({
                "finish__design__instance__count__stdcell": 582.5,
            }))


# ---------------------------------------------------------------------------
# DRC 报告
# ---------------------------------------------------------------------------


class TestRouteDrcReport:
    def test_empty_is_zero(self) -> None:
        assert parse_route_drc_report("") == 0
        assert parse_route_drc_report("   \n  \n") == 0

    def test_counts_violation_lines(self) -> None:
        text = (
            "violation type: Metal Spacing\n"
            "  srcs: net1 net2\n"
            "violation type: Metal Short\n"
            "  srcs: net3\n"
        )
        assert parse_route_drc_report(text) == 2

    def test_ignores_other_lines(self) -> None:
        text = "some header\nviolation type: X\ntrailing text\n"
        assert parse_route_drc_report(text) == 1


# ---------------------------------------------------------------------------
# 报告模型红线
# ---------------------------------------------------------------------------


class TestOrfsReportModel:
    def test_signoff_always_false(self) -> None:
        report = OrfsReport(
            status="OK", run_id="r1", platform="sky130hd",
            design="fifo", isolation="docker",
        )
        assert report.signoff is False
        assert report.simulation_pass is False

    def test_cannot_set_signoff_true(self) -> None:
        with pytest.raises(ValidationError):
            OrfsReport(
                status="OK", run_id="r1", platform="sky130hd", design="fifo",
                isolation="docker", signoff=True,
            )

    def test_scopes_declared(self) -> None:
        report = OrfsReport(
            status="OK", run_id="r1", platform="sky130hd",
            design="fifo", isolation="docker",
        )
        # 必须显式声明非签核口径，不能留空让人误读。
        assert report.timing_scope == "single_corner_orfs_finish"
        assert report.drc_scope == "detailed_router_only"

    def test_frozen(self) -> None:
        report = OrfsReport(
            status="OK", run_id="r1", platform="sky130hd",
            design="fifo", isolation="docker",
        )
        with pytest.raises(ValidationError):
            report.status = "ERROR"  # type: ignore[misc]


class TestFinalArtifacts:
    def test_expected_artifacts_declared(self) -> None:
        assert "6_final.gds" in FINAL_ARTIFACTS
        assert "6_final.def" in FINAL_ARTIFACTS
        assert "6_final.spef" in FINAL_ARTIFACTS
        assert "6_final.v" in FINAL_ARTIFACTS
