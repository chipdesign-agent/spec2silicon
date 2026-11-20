"""以真实 Verilator 5.050 产物为基线；损坏输入只用于错误路径。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.errors import CoverageReportError
from app.models.coverage import CoverageMetric, CoverageThresholds
from app.tools.eda.coverage import check_quality, parse_coverage

FIXTURES = Path(__file__).parents[1] / "fixtures/coverage/verilator-5.050"


def parse(directory: Path):
    return parse_coverage(
        directory / "coverage.info", directory / "toggle.info", directory / "summary.txt"
    )


@pytest.mark.parametrize("suite", ["visible", "hidden"])
def test_real_fixture_provenance_and_points(suite):
    directory = FIXTURES / suite
    provenance = json.loads((directory / "provenance.json").read_text())
    assert provenance["exit_code"] == 0
    for name, checksum in provenance["files"].items():
        assert hashlib.sha256((directory / name).read_bytes()).hexdigest() == checksum
    report = parse(directory)
    assert report.line.total == 4
    assert report.toggle.total == 330
    assert report.line.hit == report.tool_summary["line"].hit
    assert report.toggle == report.tool_summary["toggle"]
    assert list(report.per_file[0].line_counts) == [47, 68, 69, 70]
    assert report.per_file[0].uncovered_lines == []
    # 内存行上有 256 个方向点，不能折叠成一个 DA 行。
    assert len([key for key in report.per_file[0].toggle_counts if key.startswith("32:")]) == 256


@pytest.fixture
def reports(tmp_path):
    for name in ("coverage.info", "toggle.info", "summary.txt"):
        (tmp_path / name).write_bytes((FIXTURES / "visible" / name).read_bytes())
    return tmp_path


@pytest.mark.parametrize("name", ["coverage.info", "toggle.info", "summary.txt"])
@pytest.mark.parametrize(
    "damage,code",
    [
        (b"", "COVERAGE_REPORT_EMPTY"),
        (b" \n", "COVERAGE_REPORT_EMPTY"),
        (b"not a report", "COVERAGE_REPORT_FORMAT"),
        (b"\xff", "COVERAGE_REPORT_FORMAT"),
    ],
)
def test_empty_malformed_reports(reports, name, damage, code):
    (reports / name).write_bytes(damage)
    with pytest.raises(CoverageReportError) as error:
        parse(reports)
    assert error.value.code == code


def test_missing_report(tmp_path):
    with pytest.raises(CoverageReportError) as error:
        parse(tmp_path)
    assert error.value.code == "COVERAGE_REPORT_MISSING"


@pytest.mark.parametrize(
    "old,new,code",
    [
        ("DA:47,796", "DA:47,-1", "COVERAGE_REPORT_FORMAT"),
        ("DA:47,796", "DA:0,796", "COVERAGE_REPORT_FORMAT"),
        ("DA:47,796", "DA:47,796\nDA:47,796", "COVERAGE_REPORT_FORMAT"),
        ("end_of_record", "", "COVERAGE_REPORT_FORMAT"),
        ("BRF:0", "BRF:2", "COVERAGE_REPORT_MISMATCH"),
        ("BRH:0", "BRH:x", "COVERAGE_REPORT_FORMAT"),
        ("BRF:0\nBRH:0\n", "", "COVERAGE_REPORT_FORMAT"),
        ("DA:47,796", "DA:47,796\nFN:47,bogus", "COVERAGE_REPORT_FORMAT"),
    ],
)
def test_lcov_damage(reports, old, new, code):
    path = reports / "coverage.info"
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new))
    with pytest.raises(CoverageReportError) as error:
        parse(reports)
    assert error.value.code == code


@pytest.mark.parametrize(
    "old,new",
    [
        ("BRH:330", "BRH:71"),
        ("BRF:330", "BRF:329"),
        ("BRDA:19,0,0,796", "BRDA:19,0,0,0"),
    ],
)
def test_toggle_summary_mismatch(reports, old, new):
    path = reports / "toggle.info"
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new))
    with pytest.raises(CoverageReportError) as error:
        parse(reports)
    assert error.value.code == "COVERAGE_REPORT_MISMATCH"


def test_tool_summary_mismatch(reports):
    path = reports / "summary.txt"
    path.write_text(path.read_text().replace("330/330", "329/330"))
    with pytest.raises(CoverageReportError) as error:
        parse(reports)
    assert error.value.code == "COVERAGE_REPORT_MISMATCH"


def test_multi_file_grouping(reports):
    for name in ("coverage.info", "toggle.info"):
        path = reports / name
        text = path.read_text()
        path.write_text(text + text.replace("fifo.sv", "second.sv"))
    path = reports / "summary.txt"
    path.write_text(path.read_text().replace("330/330", "660/660").replace("4/  4", "8/  8"))
    report = parse(reports)
    assert len(report.per_file) == 2
    assert report.line.total == 8
    assert report.toggle.total == 660
    assert all(file.toggle.total == 330 for file in report.per_file)


def test_explicit_quality_thresholds():
    report = parse(FIXTURES / "visible")
    assert check_quality(report, CoverageThresholds(line_min=100, toggle_min=100)).passed
    assert check_quality(report, CoverageThresholds(line_min=100)).toggle_pass is None
    with pytest.raises(ValidationError):
        CoverageThresholds()
    for invalid in [-1, 101, float("nan"), float("inf")]:
        with pytest.raises(ValidationError):
            CoverageThresholds(line_min=invalid)
    assert CoverageMetric(hit=0, total=0).percent is None
    with pytest.raises(ValidationError):
        CoverageMetric(hit=1, total=0)


def test_bench_default_and_summary_contract(tmp_path):
    from scripts.bench_debug import (
        ALL_SAMPLES,
        BenchContext,
        _parse_args,
        attach_coverage,
        judge,
        summarize,
    )

    assert not _parse_args(["--mode", "replay"]).with_coverage
    assert _parse_args(["--mode", "replay", "--with-coverage"]).with_coverage
    sample = next(sample for sample in ALL_SAMPLES if sample.env_fault)
    # 这里只验证字典契约，不把构造的元数据称为仿真证据。
    entry = {
        "sample": sample.name,
        "tier": sample.tier,
        "notes": [],
        "status": "FAILED",
        "rtl_checksum_before": "same",
        "rtl_checksum_after": "same",
        "category_hit": True,
        "wall_seconds": 0,
    }
    before = summarize([entry])
    problems = judge(entry, sample)
    ctx = BenchContext(
        mode="replay", record_dir=tmp_path, max_retries=2, timeout_s=10, out_dir=tmp_path
    )
    attach_coverage(entry, sample, ctx)
    assert entry["coverage"]["status"] == "NOT_RUN"
    assert summarize([entry]) == before
    assert judge(entry, sample) == problems
