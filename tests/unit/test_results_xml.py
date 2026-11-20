"""``results.xml`` 解析器的单元测试。

注意：本文件里的 XML 是**手工构造的解析器输入**，只用于验证解析/拒收逻辑，
不代表任何真实仿真结果；真实仿真结论只认 ``examples/fifo`` 跑出来的 results.xml。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.errors import SimulationResultError
from app.tools.eda.results_xml import parse_results_xml

GOOD_XML = """<?xml version="1.0" encoding="UTF-8"?>
<testsuites name="results">
  <testsuite name="all" tests="3" failures="0" errors="0" skipped="0" time="0.1">
    <testcase name="test_a" time="0.01"/>
    <testcase name="test_b" time="0.01"/>
    <testcase name="test_c" time="0.01"/>
  </testsuite>
</testsuites>
"""

FAILING_XML = """<?xml version="1.0" encoding="UTF-8"?>
<testsuites name="results">
  <testsuite name="all" tests="2" failures="1" errors="0" skipped="0" time="0.1">
    <testcase name="test_a" time="0.01"/>
    <testcase name="test_b" time="0.01"><failure message="mismatch"/></testcase>
  </testsuite>
</testsuites>
"""

ERROR_XML = """<?xml version="1.0" encoding="UTF-8"?>
<testsuite name="all" tests="1" failures="0" errors="1" skipped="0">
  <testcase name="test_a"><error message="boom"/></testcase>
</testsuite>
"""


def _write(tmp_path: Path, text: str, name: str = "results.xml") -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def test_parses_testcase_counts(tmp_path: Path):
    counts = parse_results_xml(_write(tmp_path, GOOD_XML))
    assert (counts.tests, counts.failures, counts.skipped) == (3, 0, 0)


def test_failure_element_counts_as_failure(tmp_path: Path):
    counts = parse_results_xml(_write(tmp_path, FAILING_XML))
    assert counts.tests == 2
    assert counts.failures == 1


def test_error_element_counts_as_failure(tmp_path: Path):
    counts = parse_results_xml(_write(tmp_path, ERROR_XML))
    assert counts.tests == 1
    assert counts.failures == 1


def test_missing_file_is_rejected(tmp_path: Path):
    with pytest.raises(SimulationResultError) as excinfo:
        parse_results_xml(tmp_path / "results.xml")
    assert excinfo.value.code == "SIMULATION_RESULT_INVALID"


def test_empty_file_is_rejected(tmp_path: Path):
    path = tmp_path / "results.xml"
    path.write_text("", encoding="utf-8")
    with pytest.raises(SimulationResultError):
        parse_results_xml(path)


def test_broken_xml_is_rejected(tmp_path: Path):
    with pytest.raises(SimulationResultError):
        parse_results_xml(_write(tmp_path, "<testsuites><testsuite tests='1'>"))


def test_no_testcase_is_rejected(tmp_path: Path):
    xml = (
        '<?xml version="1.0"?>'
        '<testsuites name="results"><testsuite name="all" tests="0"/></testsuites>'
    )
    with pytest.raises(SimulationResultError):
        parse_results_xml(_write(tmp_path, xml))


def test_declared_counts_must_match_elements(tmp_path: Path):
    # 声明 failures=0，但实际有一个 failure 元素 → 自相矛盾，必须拒收
    xml = """<?xml version="1.0"?>
    <testsuites><testsuite name="all" tests="1" failures="0" errors="0" skipped="0">
      <testcase name="t"><failure message="x"/></testcase>
    </testsuite></testsuites>
    """
    with pytest.raises(SimulationResultError) as excinfo:
        parse_results_xml(_write(tmp_path, xml))
    assert "不一致" in str(excinfo.value)
