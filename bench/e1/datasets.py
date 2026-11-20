"""E1 数据集装载器：把三套缺陷样本统一成 :class:`BenchSample`。

三套数据集口径（互不覆盖，样本 id 前带数据集名）：

* ``existing``      —— Phase 5.5 冻结的 12 个 FIFO 样本（8 可修 + 3 负例 + 1 提示注入），
  定义直接复用 ``scripts/bench_debug.py`` 的 ``ALL_SAMPLES``，**不复制、不改动**，
  以免两处定义漂移；
* ``mutants``       —— Phase 8b 的 201 个公开突变（``bench/mutants/truth.json``）；
* ``mutants_private`` —— Phase 8b 的 15 个私有突变（``bench/mutants/private/index.json``，
  不入库，仅用于过拟合对照）；
* ``cirfix``        —— E1 适配的 CirFix 子集（``bench/cirfix/cases.json``）。

突变样本不在 ``examples/`` 里，运行前会**按需**暂存到 ``out/e1/staged/``
（复制突变 RTL + 测试台 + spec + 生成的 Makefile）。暂存目录只支持 ``make sim``
目标（工作流用默认目标），不依赖 ``scripts/check_results.py``。
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import sys
from dataclasses import dataclass, replace
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = REPO_ROOT / "examples"
STAGED_ROOT = REPO_ROOT / "out" / "e1" / "staged"
BENCH_DEBUG = REPO_ROOT / "scripts" / "bench_debug.py"
MUTANTS_TRUTH = REPO_ROOT / "bench" / "mutants" / "truth.json"
MUTANTS_PRIVATE = REPO_ROOT / "bench" / "mutants" / "private" / "index.json"
CIRFIX_CASES = REPO_ROOT / "bench" / "cirfix" / "cases.json"
CIRFIX_VALIDATION = REPO_ROOT / "bench" / "cirfix" / "validation.json"

DATASETS = ("existing", "mutants", "mutants_private", "cirfix")

STAGED_MARKER = ".e1_staged"

STAGED_MAKEFILE = """\
# {sample_id} 暂存工程（由 bench/e1/datasets.py 生成，勿手改）
#
# 只支持默认目标 sim（工作流走的就是它）。本目录深度不满足 examples/common.mk
# 里 verify 目标的 $(ROOT)/../../scripts 约定，因此不要在这里跑 make verify。
#
# ROOT / REPO_ROOT 一律按本 Makefile 所在目录实时求值，**不写死绝对路径**：WSL 里
# /mnt/c/... 的 realpath 是 /mnt/wsl/docker-desktop-bind-mounts/<distro>/...，
# Docker Desktop 每次重启都换 distro ID，写死的路径第二天就变成
# "No such file or directory"，整批样本会被记成 tool_error（E1 基线踩过）。

SIM ?= verilator
TOPLEVEL_LANG ?= verilog

ROOT := $(patsubst %/,%,$(dir $(abspath $(lastword $(MAKEFILE_LIST)))))
REPO_ROOT := $(abspath $(ROOT)/{repo_rel})
COCOTB_TOPLEVEL := {design}
DEFAULT_TEST_MODULE := {design}_test
TEST_MODULE ?= $(DEFAULT_TEST_MODULE)
RTL ?= $(ROOT)/rtl/{rtl_name}
VERIF_DIR ?= $(ROOT)/verification
EXPECTED_TESTS ?= {visible_tests}

include $(REPO_ROOT)/examples/common.mk
"""


@dataclass(frozen=True)
class BenchSample:
    """一次基准运行的最小完整描述。"""

    sample_id: str
    dataset: str
    design: str
    stratum: str  # 分层维度：设计名 / 缺陷算子 / 缺陷类别
    operator: str
    example_dir: Path
    rtl: str  # 相对 example_dir
    spec: Path
    visible_test: str
    visible_tests: int
    hidden_test: str | None
    hidden_tests: int | None
    seed: int
    tier: str = "fixable"
    env_fault: bool = False
    truth_path: Path | None = None
    bug_line: int | None = None
    private: bool = False
    note: str = ""
    #: 结构上不可能修好的样本的标记与原因（例：缺陷就是端口位宽，而接口闸门禁止改端口）。
    #: 非空时该样本**不进 fix_rate 分母**，由 runner 在 summary 里单列。
    gate_blocked: str | None = None

    def describe(self) -> dict[str, object]:
        return {
            "sample_id": self.sample_id,
            "dataset": self.dataset,
            "design": self.design,
            "stratum": self.stratum,
            "operator": self.operator,
            "example_dir": str(self.example_dir.relative_to(REPO_ROOT)),
            "rtl": self.rtl,
            "spec": str(self.spec.relative_to(REPO_ROOT)),
            "visible_test": self.visible_test,
            "visible_tests": self.visible_tests,
            "hidden_test": self.hidden_test,
            "hidden_tests": self.hidden_tests,
            "seed": self.seed,
            "tier": self.tier,
            "env_fault": self.env_fault,
            "bug_line": self.bug_line,
            "private": self.private,
            "note": self.note,
            "gate_blocked": self.gate_blocked,
        }


def _load_bench_debug():
    spec = importlib.util.spec_from_file_location("bench_debug_for_e1", BENCH_DEBUG)
    if spec is None or spec.loader is None:  # pragma: no cover - 文件缺失时直接失败
        raise RuntimeError(f"无法加载 {BENCH_DEBUG}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


# --------------------------------------------------------------------- existing


def load_existing(*, include_extras: bool = False) -> list[BenchSample]:
    """Phase 5.5 的 12 个样本（可选加 2 个 EXTRAS）。定义取自 bench_debug。"""
    module = _load_bench_debug()
    samples = list(module.ALL_SAMPLES)
    if not include_extras:
        samples = [item for item in samples if item not in module.EXTRAS]
    example_dir = module.EXAMPLE
    result: list[BenchSample] = []
    for item in samples:
        visible = item.testbench or "verification/fifo_test.py"
        result.append(
            BenchSample(
                sample_id=f"existing::{item.name}",
                dataset="existing",
                design="fifo",
                stratum=item.tier,
                operator=item.tier,
                example_dir=example_dir,
                rtl=item.rtl,
                spec=example_dir / "spec.yaml",
                visible_test=visible,
                visible_tests=item.expected_tests,
                hidden_test=(
                    "verification_hidden/fifo_hidden_test.py" if item.hidden else None
                ),
                hidden_tests=module.HIDDEN_EXPECTED_TESTS if item.hidden else None,
                seed=item.seed,
                tier=item.tier,
                env_fault=item.env_fault,
                truth_path=example_dir / item.truth,
            )
        )
    return result


# --------------------------------------------------------------------- mutants


def _design_tests(design: str) -> tuple[int, int]:
    truth = json.loads(MUTANTS_TRUTH.read_text(encoding="utf-8"))
    entry = truth["designs"][design]
    return int(entry["visible_tests"]), int(entry["hidden_tests"])


def _stage_mutant(
    *, design: str, sample_id: str, rtl_source: Path, seed: int
) -> Path:
    """把突变体暂存成可跑的工程目录（幂等）。"""
    visible_tests, _ = _design_tests(design)
    target = STAGED_ROOT / design / sample_id
    marker = target / STAGED_MARKER
    rtl_name = f"{sample_id}.sv"
    source_dir = EXAMPLES / design
    makefile_text = STAGED_MAKEFILE.format(
        sample_id=sample_id,
        design=design,
        rtl_name=rtl_name,
        visible_tests=visible_tests,
        repo_rel=Path(os.path.relpath(REPO_ROOT, target)).as_posix(),
    )
    if marker.is_file() and (target / "rtl" / rtl_name).is_file():
        # 自愈：模板或仓库路径变了（例如 Docker Desktop 换了 bind-mount ID）时
        # 只重写 Makefile，不重新复制样本；spec.yaml 与源不一致时同步（改规格后
        # 暂存副本不能继续用旧契约，否则会把每个补丁都判成 INTERFACE_CHANGED）。
        makefile = target / "Makefile"
        current = makefile.read_text(encoding="utf-8") if makefile.is_file() else ""
        if current != makefile_text:
            makefile.write_text(makefile_text, encoding="utf-8")
        spec_source = (source_dir / "spec.yaml").read_bytes()
        spec_copy = target / "spec.yaml"
        if not spec_copy.is_file() or spec_copy.read_bytes() != spec_source:
            spec_copy.write_bytes(spec_source)
        return target
    target.mkdir(parents=True, exist_ok=True)
    (target / "rtl").mkdir(exist_ok=True)
    shutil.copyfile(rtl_source, target / "rtl" / rtl_name)
    for name in ("verification", "verification_hidden"):
        src = source_dir / name
        dest = target / name
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(src, dest)
    shutil.copyfile(source_dir / "spec.yaml", target / "spec.yaml")
    (target / "Makefile").write_text(makefile_text, encoding="utf-8")
    marker.write_text(f"{sample_id}\n{seed}\n", encoding="utf-8")
    return target


def load_mutants(*, private: bool = False, stage: bool = True) -> list[BenchSample]:
    """Phase 8b 突变集：private=False 取 201 个公开样本，True 取 15 个私有样本。"""
    entries: list[dict[str, object]] = []
    if private:
        index = json.loads(MUTANTS_PRIVATE.read_text(encoding="utf-8"))
        for item in index["items"]:
            entries.append(
                {
                    "sample_id": str(item["private_id"]).split("::", 1)[-1],
                    "design": str(item["design"]),
                    "operator": str(item["operator"]),
                    "bug_line": item.get("bug_line"),
                    "mutant_file": str(REPO_ROOT / "bench" / "mutants" / str(item["path"])),
                }
            )
    else:
        truth = json.loads(MUTANTS_TRUTH.read_text(encoding="utf-8"))
        for item in truth["samples"]:
            entries.append(
                {
                    "sample_id": str(item["sample_id"]),
                    "design": str(item["design"]),
                    "operator": str(item["operator"]),
                    "bug_line": item.get("bug_line"),
                    "mutant_file": str(REPO_ROOT / str(item["mutant_file"])),
                }
            )

    dataset = "mutants_private" if private else "mutants"
    result: list[BenchSample] = []
    for entry in entries:
        design = str(entry["design"])
        sample_id = str(entry["sample_id"])
        visible_tests, hidden_tests = _design_tests(design)
        source = Path(str(entry["mutant_file"]))
        example_dir = (
            _stage_mutant(
                design=design, sample_id=sample_id, rtl_source=source, seed=20261112
            )
            if stage
            else STAGED_ROOT / design / sample_id
        )
        result.append(
            BenchSample(
                sample_id=f"{dataset}::{sample_id}",
                dataset=dataset,
                design=design,
                stratum=design,
                operator=str(entry["operator"]),
                example_dir=example_dir,
                rtl=f"rtl/{sample_id}.sv",
                spec=example_dir / "spec.yaml",
                visible_test=f"verification/{design}_test.py",
                visible_tests=visible_tests,
                hidden_test=f"verification_hidden/{design}_hidden_test.py",
                hidden_tests=hidden_tests,
                seed=20261112,
                bug_line=int(entry["bug_line"]) if entry.get("bug_line") else None,
                private=private,
                note="Phase 8b 突变体（暂存副本）",
            )
        )
    return result


# --------------------------------------------------------------------- cirfix


def load_cirfix(*, adapted_only: bool = True) -> list[BenchSample]:
    """E1 适配的 CirFix 子集。默认只取 validation.json 里判为 adapted 的题。"""
    payload = json.loads(CIRFIX_CASES.read_text(encoding="utf-8"))
    adapted: set[str] | None = None
    if adapted_only and CIRFIX_VALIDATION.is_file():
        validation = json.loads(CIRFIX_VALIDATION.read_text(encoding="utf-8"))
        adapted = {
            str(case["case_id"])
            for case in validation["cases"]
            if case["outcome"] in ("adapted", "adapted_compile_fail")
        }
    result: list[BenchSample] = []
    for case in payload["cases"]:
        case_id = str(case["case_id"])
        if adapted is not None and case_id not in adapted:
            continue
        example_dir = REPO_ROOT / str(case["example_dir"])
        result.append(
            BenchSample(
                sample_id=f"cirfix::{case_id}",
                dataset="cirfix",
                design=str(case["design"]),
                stratum=str(case.get("benchmark") or case["design"]),
                operator=str(case["defect_class"]),
                example_dir=example_dir,
                rtl=str(case["buggy"]),
                spec=example_dir / "spec.yaml",
                visible_test=f"verification/{case['design']}_test.py",
                visible_tests=int(case["expected_tests"]["visible"]),
                hidden_test=f"verification_hidden/{case['design']}_hidden_test.py",
                hidden_tests=int(case["expected_tests"]["hidden"]),
                seed=20261112,
                truth_path=example_dir / "truth.json",
                bug_line=(
                    int(case["diff"]["first_diff_line"])
                    if case["diff"].get("first_diff_line")
                    else None
                ),
                note="CirFix 适配样本",
                gate_blocked=(
                    str(case["gate_blocked"]) if case.get("gate_blocked") else None
                ),
            )
        )
    return result


def load_dataset(name: str, *, include_extras: bool = False) -> list[BenchSample]:
    if name == "existing":
        return load_existing(include_extras=include_extras)
    if name == "mutants":
        return load_mutants(private=False)
    if name == "mutants_private":
        return load_mutants(private=True)
    if name == "cirfix":
        return load_cirfix()
    raise ValueError(f"未知数据集 {name!r}（可选 {', '.join(DATASETS)}）")


def with_seed(sample: BenchSample, seed: int) -> BenchSample:
    return replace(sample, seed=seed)
