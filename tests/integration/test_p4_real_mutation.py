"""P4-6d：enhanced-v1 独立变异的**真实执行**证据（Verilator + Cocotb）。

这一层不用假 runner：``MutationRunner`` 拿到的就是 :class:`CocotbRunner`，每条已登
记变换都会真实编译并仿真一次。公开结论必须能反向追到私有归档里的原生
``results.xml``，否则一律判 INVALID——分数不是算出来的，是跑出来的（红线 1/8）。

覆盖的合同点：

* Golden 控制：全部登记公开/隐藏 suite 都真实通过；控制不通过时八条必须 BLOCKED；
* 八类固定分母有序、ID 不重复，公开报告不含私有诊断（``raw_evidence_access=private``）；
* 每条 KILLED 都来自真实 failure 计数，每条 SURVIVED 都是真实全通过 + 退出码 0；
* 公开 ``evidence_digest`` 逐字节等于私有归档文件的摘要，归档内 XML 摘要与磁盘一致；
* 候选工程确实改写了 RTL：登记片段只出现一次，落盘正文与 golden 不同。

成本说明：一次 campaign =（1 控制 + 8 变换）× 4 suite ≈ 36 次真实仿真，因此挂
``mutation_real``，默认不收集，须 ``CDA_MUTATION_IT=1``（``make mutation-it``）。
"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest

from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind
from app.models.rtl_bundle import RTLBundle
from app.models.workflow_contracts import stable_digest
from app.models.workflow_report_v2 import WorkflowOptionsV2
from app.runtime.env import eda_prefix, with_eda_on_path
from app.runtime.process import ProcessExecutor
from app.storage.artifact_store import ArtifactStore, sha256_of
from app.tools.eda.cocotb_runner import CocotbRunner
from app.tools.eda.mutation import MutationRunner
from app.tools.eda.results_xml import parse_results_xml
from app.tools.eda.rtl_bundle import store_registered_bundle
from app.verification.mutation_v2.catalog import registered_plan
from app.verification.mutation_v2.models import MUTATION_CLASSES, MutationPolicy
from app.verification.registry import get_design_profile, load_registered_spec
from app.workflow.v2.dependencies import capture_dependencies

REPO = Path(__file__).resolve().parents[2]
DESIGN = "fifo"
SEED = 20261112
RUN_ID = "p4mut-fifo"
TIMEOUT_S = 1800.0

#: 私有归档必须落在仓库内：``MutationRunner`` 只接受仓库内暂存文件（构建键约束）。
STORE_ROOT = REPO / "scratch" / "p4-mutation-store"

#: enhanced-v1 登记的四套 suite：(可见性, 预期用例数)。控制阶段逐条真实复核。
CONTROL_SUITES = {
    "fifo_enhanced_test": ("visible", 6),
    "fifo_test": ("visible", 7),
    "fifo_enhanced_hidden_test": ("hidden", 3),
    "fifo_hidden_test": ("hidden", 3),
}


def _verilator_available() -> bool:
    return (eda_prefix() / "bin" / "verilator").is_file() or shutil.which("verilator") is not None


#: 缺工具时整模块 skip 并写明期望路径；不把"没跑"伪装成"跑过"。
_SKIP_REASON = f"未找到真实 Verilator（期望 {eda_prefix() / 'bin' / 'verilator'}）"

pytestmark = [
    pytest.mark.integration,
    pytest.mark.requires_verilator,
    pytest.mark.mutation_real,
    pytest.mark.skipif(_verilator_available() is False, reason=_SKIP_REASON),
]


@pytest.fixture(scope="module")
def campaign():
    """真实跑一遍完整 campaign（约 36 次仿真），三个用例共用同一份证据。"""

    shutil.rmtree(STORE_ROOT, ignore_errors=True)  # 只保留最近一次执行，避免与历史混读
    store = ArtifactStore(STORE_ROOT)
    profile = get_design_profile(DESIGN, root=REPO, verification_package="enhanced-v1")
    golden = store_registered_bundle(
        store, RUN_ID, root=REPO, top=profile.top, entry=profile.golden_rtl,
        sources=profile.golden_sources, parameters=profile.parameter_values,
    )
    specification = store.put_json(
        run_id=RUN_ID, name="spec", kind=ArtifactKind.SPEC,
        payload=load_registered_spec(profile, root=REPO).model_dump(mode="json"),
    )
    # 身份全部来自真实依赖快照，不手填摘要（红线 8）。
    manifest = capture_dependencies(
        profile=profile, specification=specification, rtl=golden.entry, rtl_bundle=golden,
        options=WorkflowOptionsV2(), store=store, root=REPO,
    )
    runner = CocotbRunner(
        ProcessExecutor(base_env=with_eda_on_path(os.environ), default_cwd=REPO),
        store, example_dir=REPO / "examples" / DESIGN, design=DESIGN,
    )
    evidence = MutationRunner(
        runner, store, root=REPO, profile=profile, seed=SEED, timeout_s=TIMEOUT_S,
    ).run(
        run_id=RUN_ID, candidate=golden, policy=MutationPolicy(mode="report-only"),
        verification_files=tuple(REPO / item.path for item in manifest.files),
        verification_digest=manifest.verification_digest,
        specification_digest=manifest.specification_digest,
        environment_digest=stable_digest(manifest.environment.comparison_payload()),
        environment_known=manifest.environment.complete,
    )
    private = [path for path in STORE_ROOT.iterdir() if path.name.startswith("private-mutation-")]
    assert len(private) == 1, f"私有归档子命名空间不唯一：{[p.name for p in private]}"
    return evidence, store, private[0], golden


def private_archive(root: Path, name: str) -> tuple[bytes, dict]:
    """按名称读回私有归档字节；同一子命名空间内该名字只应有一个版本链。

    只匹配 ``<name>/<name>.json``：归档目录里还有 store 自己写的 ``meta.json``，
    它是元数据而不是被摘要覆盖的证据正文。
    """

    matches = sorted(root.glob(f"{name}/v*/{name}.json"))
    assert len(matches) == 1, f"私有归档 {name} 不唯一：{[str(p) for p in matches]}"
    data = matches[0].read_bytes()
    return data, json.loads(data)


def suite_ref(store: ArtifactStore, record: dict) -> bytes:
    """取回某条 suite 记录绑定的原生 XML 字节（引用缺失即契约失败）。"""

    ref = ArtifactRef.model_validate(record["results_xml"])
    data = store.read_bytes(ref)
    assert ref.checksum == sha256_of(data), f"{record['suite']} 归档摘要与磁盘不一致"
    assert ref.kind == ArtifactKind.RESULTS_XML
    return data


# --------------------------------------------------------------- 判定链自洽

def test_real_mutation_campaign_controls_and_entries_are_evaluated(campaign) -> None:
    """控制真实通过、八条全部可判读：分数只能由真实 results.xml 推出来。"""

    evidence, store, private, _golden = campaign

    assert evidence.control.status == "PASSED"
    assert evidence.control.expected_suites == len(CONTROL_SUITES)
    assert evidence.control.completed_suites == evidence.control.expected_suites
    assert evidence.quality_status == "evaluated"
    assert evidence.readable == evidence.total == 8
    assert evidence.simulation_pass is False  # 变异结论永不替代仿真 PASS（红线 9）
    assert tuple(item.category for item in evidence.entries) == MUTATION_CLASSES
    assert len({item.id for item in evidence.entries}) == 8

    # 公开报告的摘要与磁盘字节一致；引用可读回，数字不是写出来的。
    report_bytes = store.read_bytes(evidence.report)
    assert evidence.report.checksum == sha256_of(report_bytes)
    payload = json.loads(report_bytes)
    assert payload["raw_evidence_access"] == "private"
    assert payload["design"] == DESIGN and payload["verification_package"] == "enhanced-v1"
    assert payload["bundle_digest"] == evidence.bundle_digest
    assert payload["plan_digest"] == registered_plan(DESIGN, evidence.parameters).digest
    assert payload["total"] == 8 and payload["readable"] == 8
    # 公开侧不许泄漏私有诊断：逐 suite 记录与原生 XML 只在私有归档里。
    assert "results_xml" not in report_bytes.decode("utf-8")
    assert b"<testcase" not in report_bytes

    killed = 0
    for entry in evidence.entries:
        assert entry.verdict in {"KILLED", "SURVIVED"}, f"{entry.id} 不可判读：{entry.reason_code}"
        raw, archived = private_archive(private, entry.id)
        # 公开摘要必须逐字节命中私有归档，否则"结论"与"证据"是两回事。
        assert entry.evidence_digest == sha256_of(raw)
        assert archived["verdict"] == entry.verdict
        assert archived["transform"]["id"] == entry.id
        records = archived["suites"]
        assert len(records) == len(CONTROL_SUITES)
        assert {item["suite"] for item in records} == set(CONTROL_SUITES)
        for record in records:
            visibility, expected = CONTROL_SUITES[record["suite"]]
            assert record["visibility"] == visibility
            assert record["bundle_digest"] == entry.candidate_digest
            assert record["expected_tests"] == expected
            assert record["execution"] is not None and record["configuration"] is not None
            counts = parse_results_xml(store.path_of(ArtifactRef.model_validate(record["results_xml"])))
            data = suite_ref(store, record)
            assert b"<testcase" in data, f"{record['suite']} 归档的不是真实用例结果"
            assert (counts.tests, counts.failures, counts.skipped) == (
                record["tests"], record["failures"], record["skipped"],
            )
        failures = sum(record["failures"] for record in records)
        exits = {record["exit_code"] for record in records}
        if entry.verdict == "KILLED":
            killed += 1
            assert failures > 0, f"{entry.id} 判为 KILLED 但没有任何真实 failure"
            assert exits <= {0, 1, 2}, f"{entry.id} 的检出来自异常退出而非测试失败"
        else:
            assert failures == 0 and exits == {0}, f"{entry.id} 的 SURVIVED 必须有真实全通过"

    assert evidence.killed == killed
    assert evidence.score == pytest.approx(100.0 * killed / 8)
    assert payload["killed"] == killed
    assert evidence.gate_passed is True  # report-only：完整性即门禁，分数不作假


# ------------------------------------------------------------- 控制独立性

def test_real_mutation_control_is_reevaluated_not_copied(campaign) -> None:
    """控制必须是一次独立真实执行：身份等于 golden，判定与八个候选互不顶替。"""

    evidence, store, private, golden = campaign
    _raw, control = private_archive(private, "control")
    records = control["suites"]

    # 控制阶段的身份就是已登记 golden（原始诊断只存于私有归档，公开侧只能看到摘要）。
    assert evidence.control.golden_digest == golden.digest
    assert RTLBundle.model_validate(control["golden"]).digest == golden.digest
    assert len(records) == len(CONTROL_SUITES)
    for record in records:
        assert record["verdict"] == "SURVIVED", record["reason_code"]
        assert record["bundle_digest"] == golden.digest
        counts = parse_results_xml(store.path_of(ArtifactRef.model_validate(record["results_xml"])))
        assert (counts.tests, counts.failures, counts.skipped) == (CONTROL_SUITES[record["suite"]][1], 0, 0)
    # 八个候选与 golden 互不相同：变换确实生效，而不是把控制结果抄一遍。
    candidates = {item.candidate_digest for item in evidence.entries}
    assert golden.digest not in candidates
    assert len(candidates) == 8


# ------------------------------------------------------------ 变换确实生效

def test_transform_mutations_actually_reach_the_rtl(campaign) -> None:
    """每条候选都要真的落到 RTL 正文：片段唯一、正文变化、可追回归档字节。"""

    evidence, store, private, golden = campaign
    profile = get_design_profile(DESIGN, root=REPO, verification_package="enhanced-v1")
    golden_text = (REPO / profile.golden_rtl).read_text("utf-8")
    golden_files = {item.path: store.read_text(item.artifact) for item in golden.files}
    plan = registered_plan(DESIGN, evidence.parameters)

    for transform, entry in zip(plan.transforms, evidence.entries, strict=True):
        _raw, archived = private_archive(private, entry.id)
        candidate = archived["candidate"]
        assert candidate is not None, f"{entry.id} 没有生成候选工程"
        mutated = RTLBundle.model_validate(candidate)
        assert mutated.digest == entry.candidate_digest
        assert mutated.top == DESIGN
        assert mutated.parameters == profile.parameter_values == {"DATA_WIDTH": 8, "DEPTH": 16}

        # 登记片段在 golden 里唯一存在（禁止模糊匹配），且正文一字不改地保留。
        assert golden_text.count(transform.before) == 1, f"{transform.id} 前置片段不唯一"
        assert transform.before != transform.after
        texts = {item.path: store.read_text(item.artifact) for item in mutated.files}
        assert transform.path in texts
        assert texts[transform.path] != golden_files[transform.path], f"{transform.id} 未改动正文"
        assert texts[transform.path].count(transform.after) == 1, f"{transform.id} 变换结果未落盘"
        # 除被改文件外，其余正文必须逐字节相同（不许顺手改别的文件）。
        assert {path: text for path, text in texts.items() if path != transform.path} == {
            path: text for path, text in golden_files.items() if path != transform.path
        }
