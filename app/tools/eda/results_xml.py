"""``results.xml`` 解析 —— 红线 1 的唯一证据入口。

规则：
* 只认 cocotb 真实生成的 ``results.xml``；文件缺失、为空、不可解析一律抛
  :class:`~app.errors.SimulationResultError`，**不得**因为进程退出码为 0 就判定 PASS；
* 计数以 ``<testcase>`` 元素为准（failures/errors 都算失败），并交叉校验
  ``<testsuite>`` 上声明的 tests/failures，二者矛盾即拒收。
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

from app.errors import SimulationResultError
from app.models.diagnostics import FailedTest
from app.models.enums import Verdict
from app.models.results import SimulationCounts, derive_simulation_verdict

_FAILURE_TAGS = frozenset({"failure", "error"})
_SKIP_TAGS = frozenset({"skipped"})
MESSAGE_HEAD_CHARS = 200
MAX_XML_BYTES = 16 * 1024 * 1024


@dataclass(frozen=True)
class SimulationAssessment:
    """原流程与企业流程共享的原生计数及判定，不包含调度状态。"""

    counts: SimulationCounts
    verdict: Verdict


def assess_results_xml(path: str | Path, *, expected_tests: int | None) -> SimulationAssessment:
    """组合既有解析器和唯一计数判定规则，不另写 XML 或 PASS 逻辑。"""
    counts = parse_results_xml(path)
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
        if len(data) > MAX_XML_BYTES or b"<!DOCTYPE" in data.upper() or b"<!ENTITY" in data.upper():
            raise SimulationResultError("results.xml 越限或包含外部声明")
        root = ET.fromstring(data)
    except (ET.ParseError, OSError) as exc:  # XML 截断 / 被替换成日志
        raise SimulationResultError(
            "results.xml 解析失败", path=str(xml_path), error=str(exc)
        ) from exc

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
            "results.xml 中没有任何 testcase（不能当作通过）", path=str(xml_path)
        )

    try:
        _cross_check(root, tests=tests, failures=failures, skipped=skipped, path=xml_path)
    except ValueError as exc:
        raise SimulationResultError("results.xml 声明计数不是整数") from exc
    return SimulationCounts(tests=tests, failures=failures, skipped=skipped)


def _cross_check(root: ET.Element, *, tests: int, failures: int, skipped: int, path: Path) -> None:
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
