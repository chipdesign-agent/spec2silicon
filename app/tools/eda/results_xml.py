"""``results.xml`` 解析 —— 红线 1 的唯一证据入口。

规则：
* 只认 cocotb 真实生成的 ``results.xml``；文件缺失、为空、不可解析一律抛
  :class:`~app.errors.SimulationResultError`，**不得**因为进程退出码为 0 就判定 PASS；
* 计数以 ``<testcase>`` 元素为准（failures/errors 都算失败），并交叉校验
  ``<testsuite>`` 上声明的 tests/failures，二者矛盾即拒收。
"""

from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from app.errors import SimulationResultError
from app.models.diagnostics import FailedTest
from app.models.enums import Verdict
from app.models.results import SimulationCounts, derive_simulation_verdict

_FAILURE_TAGS = frozenset({"failure", "error"})
_SKIP_TAGS = frozenset({"skipped"})
MESSAGE_HEAD_CHARS = 200
MAX_XML_BYTES = 16 * 1024 * 1024
#: 报告子资源单次返回的用例行数上限；超出即拒，不做静默截断。
MAX_REPORT_ROWS = 2000


@dataclass(frozen=True)
class SimulationAssessment:
    """原流程与企业流程共享的原生计数及判定，不包含调度状态。"""

    counts: SimulationCounts
    verdict: Verdict


def assess_results_xml(path: str | Path, *, expected_tests: int | None) -> SimulationAssessment:
    """组合既有解析器和唯一计数判定规则，不另写 XML 或 PASS 逻辑。"""
    counts = parse_results_xml(path)
    return SimulationAssessment(counts, derive_simulation_verdict(counts, expected_tests))


def assess_results_bytes(data: bytes, *, expected_tests: int) -> SimulationAssessment:
    """对已复验的对象字节求结论，不复制到缓存或再次打开工作区文件。"""
    counts = _parse_results_bytes(data, source="results.xml")
    return SimulationAssessment(counts, derive_simulation_verdict(counts, expected_tests))


def parse_results_xml(path: str | Path) -> SimulationCounts:
    """解析 JUnit 风格的 ``results.xml``，返回真实计数。"""
    xml_path = Path(path)
    if not xml_path.is_file():
        raise SimulationResultError("results.xml 不存在", path=str(xml_path))
    if xml_path.stat().st_size == 0:
        raise SimulationResultError("results.xml 为空文件", path=str(xml_path))
    if xml_path.is_symlink() or xml_path.stat().st_size > MAX_XML_BYTES:
        raise SimulationResultError("results.xml 为符号链接或超过大小预算")

    try:
        with xml_path.open("rb") as handle:
            data = handle.read(MAX_XML_BYTES + 1)
    except OSError as exc:
        raise SimulationResultError("results.xml 读取失败", path=str(xml_path), error=str(exc)) from exc
    return _parse_results_bytes(data, source=str(xml_path))


def _parse_results_bytes(data: bytes, *, source: str) -> SimulationCounts:
    return _result_counts(_result_root(data, source=source), source=source)


def _result_root(data: bytes, *, source: str) -> ET.Element:
    if not 0 < len(data) <= MAX_XML_BYTES:
        raise SimulationResultError("results.xml 为空或越限", path=source)
    try:
        # 统一原生 Cocotb 报告只接受 UTF-8。先解码再检查声明，不能让另一个编码绕过检查。
        xml = data.decode("utf-8-sig")
        upper = xml.upper()
        if "\x00" in xml or "<!DOCTYPE" in upper or "<!ENTITY" in upper:
            raise SimulationResultError("results.xml 包含非法字符或外部声明", path=source)
        root = ET.fromstring(xml)
    except (ET.ParseError, UnicodeError) as exc:
        raise SimulationResultError("results.xml 解析失败", path=source, error=str(exc)) from exc

    return root


def _result_counts(root: ET.Element, *, source: str) -> SimulationCounts:
    testcases = root.iter("testcase")
    tests = failures = skipped = 0
    for case in testcases:
        tests += 1
        tags = {child.tag for child in case}
        if tags & _FAILURE_TAGS:
            failures += 1
        elif tags & _SKIP_TAGS:
            skipped += 1

    if tests == 0:
        raise SimulationResultError(
            "results.xml 中没有任何 testcase（不能当作通过）", path=source
        )

    try:
        _cross_check(root, tests=tests, failures=failures, skipped=skipped, path=source)
    except ValueError as exc:
        raise SimulationResultError("results.xml 声明计数不是整数") from exc
    return SimulationCounts(tests=tests, failures=failures, skipped=skipped)


def require_cocotb_seed(data: bytes, seed: int) -> None:
    """从新合同的 Cocotb 原生报告复验实际种子，不从默认值推断。"""
    root = _result_root(data, source="results.xml")
    cases = tuple(root.iter("testcase"))
    if not cases or any([p.get("value") for p in case.findall("properties/property")
                         if p.get("name") == "random_seed"] != [str(seed)] for case in cases):
        raise SimulationResultError("原生报告未证明实际使用了登记的 Cocotb 种子")


def testcase_verdicts(data: bytes) -> tuple[tuple[str, str, Verdict], ...]:
    """复用原生报告校验，只提取稳定身份与结论，不保留路径或测试异常正文。"""
    root = _result_root(data, source="results.xml")
    if _result_counts(root, source="results.xml").tests > 256:
        raise SimulationResultError("原生 testcase 库存超过回归采集预算")
    cases = {}
    for testcase in root.iter("testcase"):
        key = (testcase.get("classname", ""), testcase.get("name", ""))
        if key in cases or any(not part or len(part) > 256 or not part.isprintable() for part in key):
            raise SimulationResultError("原生 testcase 缺少稳定身份、名称越限或重复")
        tags = {child.tag for child in testcase}
        cases[key] = Verdict.FAIL if tags & _FAILURE_TAGS else Verdict.UNKNOWN if tags & _SKIP_TAGS else Verdict.PASS
    return tuple((suite, name, verdict) for (suite, name), verdict in sorted(cases.items()))


@dataclass(frozen=True)
class TestcaseDetail:
    """报告子资源用的一行用例明细；只保留原生 XML 里确实存在的字段。"""

    suite: str
    classname: str
    name: str
    status: Literal["PASSED", "FAILED", "ERROR", "SKIPPED"]
    seconds: float | None
    message_head: str


def testcase_details(data: bytes, *, max_cases: int = MAX_REPORT_ROWS) -> tuple[TestcaseDetail, ...]:
    """按原始文档顺序抽取用例明细，行数越限即拒，不截断后当作完整库存。

    计数交叉校验复用 :func:`_result_counts`：声明计数与元素计数矛盾时抛错，
    因此调用方拿到的行数一定等于 ``parse_results_xml`` 的 ``tests``。
    """
    root = _result_root(data, source="results.xml")
    _result_counts(root, source="results.xml")
    parents = {child: parent for parent in root.iter() for child in parent}
    rows: list[TestcaseDetail] = []
    for case in root.iter("testcase"):
        if len(rows) >= max_cases:
            raise SimulationResultError("results.xml 用例数超过报告行预算", limit=max_cases)
        tags = {child.tag for child in case}
        error = case.find("error") if "error" in tags else None
        failure = case.find("failure") if "failure" in tags else None
        skipped = case.find("skipped") if "skipped" in tags else None
        diagnostic = error if error is not None else failure if failure is not None else skipped
        # 三个候选在没有子元素时都是 None，必须先排除「无诊断」再比身份，
        # 否则通过用例会因为 ``None is None`` 被误标成 ERROR。
        status = ("PASSED" if diagnostic is None else "ERROR" if diagnostic is error
                  else "FAILED" if diagnostic is failure else "SKIPPED")
        parent = parents.get(case)
        rows.append(TestcaseDetail(
            suite="" if parent is None else str(parent.get("name", "")),
            classname=str(case.get("classname", "")), name=str(case.get("name", "")),
            status=status, seconds=_seconds(case.get("time")),
            message_head="" if diagnostic is None else _head(
                " ".join(part for part in (diagnostic.get("message"), diagnostic.text) if part)
            ),
        ))
    return tuple(rows)


def _seconds(raw: str | None) -> float | None:
    """``time`` 缺失或不是有限非负数时返回 None，不按 0 处理。"""
    if raw is None or not raw.strip():
        return None
    try:
        value = float(raw)
    except ValueError:
        return None
    return value if value >= 0 and math.isfinite(value) else None


def _cross_check(root: ET.Element, *, tests: int, failures: int, skipped: int, path: str) -> None:
    """交叉校验 testsuite 上声明的计数，防止"元素计数"与"声明计数"互相矛盾。"""
    declared_tests = 0
    declared_failures = 0
    declared_skipped = 0
    found = False
    for suite in root.iter("testsuite"):
        if "tests" not in suite.attrib:
            continue
        found = True
        declared_tests += int(suite.attrib.get("tests", 0))
        declared_failures += int(suite.attrib.get("failures", 0)) + int(
            suite.attrib.get("errors", 0)
        )
        declared_skipped += int(suite.attrib.get("skipped", 0))

    if not found:
        return  # 没声明就不校验，仍以元素计数为准

    if (declared_tests, declared_failures, declared_skipped) != (tests, failures, skipped):
        raise SimulationResultError(
            "results.xml 声明计数与实际 testcase 不一致",
            path=str(path),
            declared=(declared_tests, declared_failures, declared_skipped),
            actual=(tests, failures, skipped),
        )


def parse_failed_testcases(path: str | Path) -> list[FailedTest]:
    """抽出真实失败用例的名字与消息头（不推测、不重排）。

    与 :func:`parse_results_xml` 共用同一份文件；文件缺失/不可解析同样抛
    :class:`~app.errors.SimulationResultError`。
    """
    xml_path = Path(path)
    if not xml_path.is_file():
        raise SimulationResultError("results.xml 不存在", path=str(xml_path))
    try:
        root = ET.parse(xml_path).getroot()
    except ET.ParseError as exc:
        raise SimulationResultError(
            "results.xml 解析失败", path=str(xml_path), error=str(exc)
        ) from exc

    failed: list[FailedTest] = []
    for case in root.iter("testcase"):
        name = case.attrib.get("name") or "<unnamed>"
        for child in case:
            if child.tag not in _FAILURE_TAGS:
                continue
            message = (child.attrib.get("message") or child.text or "").strip()
            failed.append(
                FailedTest(
                    name=name,
                    kind="failure" if child.tag == "failure" else "error",
                    message_head=_head(message),
                )
            )
            break
    return failed


def validate_test_inventory(
    path: str | Path, *, suite: str, expected_ids: tuple[str, ...]
) -> tuple[str, ...]:
    """新增包的原生 test 库存核验；不改旧计数解析语义，也不执行 Python 测试。"""
    xml_path = Path(path)
    if not expected_ids or len(expected_ids) != len(set(expected_ids)):
        raise SimulationResultError("期望测试库存为空或重复")
    if (
        xml_path.is_symlink()
        or not xml_path.is_file()
        or not 0 < xml_path.stat().st_size <= 16 * 1024 * 1024
    ):
        raise SimulationResultError("测试库存 XML 缺失、越限或为符号链接")
    try:
        data = xml_path.read_bytes()
        if b"<!DOCTYPE" in data.upper() or b"<!ENTITY" in data.upper():
            raise SimulationResultError("测试库存 XML 不允许外部声明")
        root = ET.fromstring(data)
    except (ET.ParseError, OSError) as exc:
        raise SimulationResultError("测试库存 XML 解析失败") from exc
    inventory = []
    for case in root.iter("testcase"):
        name = case.get("name")
        if case.get("classname") != suite or not name:
            raise SimulationResultError("原生 testcase 不属于登记 suite 或缺少名称")
        inventory.append(name)
    if (
        len(inventory) != len(expected_ids)
        or len(set(inventory)) != len(inventory)
        or set(inventory) != set(expected_ids)
    ):
        raise SimulationResultError("原生 testcase 标识或计数与登记库存不一致")
    counts = parse_results_xml(xml_path)
    if counts.tests != len(expected_ids):
        raise SimulationResultError("原生 XML 计数与登记测试库存不一致")
    return tuple(inventory)


def _head(text: str, limit: int = MESSAGE_HEAD_CHARS) -> str:
    collapsed = " ".join(text.split())
    return collapsed if len(collapsed) <= limit else collapsed[:limit] + "…"
