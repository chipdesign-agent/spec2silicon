"""E1.5 可重定位性回归：仓库根、artifact 命名、设计名、契约闸门。

这里锁住的是 E1.5 审计确认的几类"换目录/换机器/换设计就静默出错"的问题：

* ``examples/common.mk`` 靠 ``$(ROOT)/../..`` 推仓库根 → 暂存工程（``out/e1/staged``）
  或任何被搬走的工作副本会把 ``PYTHONPATH``、``scripts/check_results.py`` 解析到
  不存在的目录（不报错，只是找不到模块/脚本）；
* ``artifact_name`` 不净化非法字符 → 带空格/中文的样本目录让 ``ArtifactRef.name``
  校验失败，整次 run exit=1；
* API worker 把 ``design`` 写死成 ``"fifo"`` → 非 FIFO 样本的 artifact 名字错位；
* ``design_label`` 只捕 ``OSError/ValueError`` → ``load_spec_yaml`` 抛的是
  ``SpecValidationError``，回退分支是死代码；
* ``cirfix_mux_4_1_kgoliya_buggy1`` 的缺陷就是端口位宽，而接口闸门禁止改端口位宽
  → 该样本在当前闸门下结构性不可修（不能算成模型失败）。

不依赖真实 LLM、不依赖 Docker、不启动仿真；``make`` 缺失时那两个用例跳过。
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from app.agent.patches import (
    PatchRejected,
    apply_model_patch,
    contract_from_spec,
    extract_interface,
)
from app.agent.spec_source import design_label, load_spec_yaml
from app.graph.main import WorkflowResult
from app.models.artifacts import NAME_PATTERN
from app.models.enums import IsolationMode, RunStatus, ToolStatus
from app.runtime.isolation import DockerProbe
from app.tools.eda.cocotb_runner import ARTIFACT_NAME_LIMIT, artifact_name

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = ROOT / "examples"
MUX_DIR = EXAMPLES / "cirfix_mux_4_1_kgoliya_buggy1"


# --------------------------------------------------------------------- common.mk


def _make_bin() -> str | None:
    """make 未必在默认 PATH 上（EDA 环境装在 ``~/.local/eda``）。"""
    found = shutil.which("make")
    if found:
        return found
    candidate = Path.home() / ".local" / "eda" / "bin" / "make"
    return str(candidate) if candidate.is_file() else None


MAKE = _make_bin()


def test_common_mk_repo_root_is_overridable() -> None:
    """仓库根必须来自一个**可覆盖**的变量，而不是到处写死层级推导。"""
    text = (EXAMPLES / "common.mk").read_text(encoding="utf-8")
    body = [
        line for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")
    ]

    assert "REPO_ROOT ?= $(abspath $(ROOT)/../..)" in body
    # 其余位置一律走 $(REPO_ROOT)：再出现 $(ROOT)/.. 说明又有地方绕过覆盖点
    offenders = [line for line in body if "$(ROOT)/.." in line and "REPO_ROOT ?=" not in line]
    assert offenders == [], f"这些行绕过了 REPO_ROOT：{offenders}"
    assert '$(REPO_ROOT)/scripts/check_results.py' in text
    assert '$(REPO_ROOT)/scripts/run_coverage.py' in text
    assert "$(REPO_ROOT):$(PYTHONPATH)" in text


def _make_harness(path: Path, body: str) -> Path:
    path.write_text(body, encoding="utf-8")
    return path


def _make_repo_root(makefile: Path, cwd: Path) -> str:
    proc = subprocess.run(
        [str(MAKE), "-s", "-f", str(makefile), "print-repo-root"],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    return proc.stdout.strip()


MAKE_TAIL = """
.PHONY: print-repo-root
print-repo-root:
\t@echo $(REPO_ROOT)
"""


@pytest.mark.skipif(MAKE is None, reason="需要 GNU make")
def test_example_dir_resolves_repo_root(tmp_path: Path) -> None:
    """``examples/<design>`` 层级下，默认推导仍然指向仓库根。"""
    design = tmp_path / "repo" / "examples" / "counter"
    design.mkdir(parents=True)
    (tmp_path / "repo" / "scripts").mkdir()
    makefile = _make_harness(
        design / "probe.mk",
        "ROOT := $(patsubst %/,%,$(dir $(abspath $(lastword $(MAKEFILE_LIST)))))\n"
        "COCOTB_TOPLEVEL := counter\n"
        "DEFAULT_TEST_MODULE := counter_test\n"
        f"include {EXAMPLES / 'common.mk'}\n" + MAKE_TAIL,
    )
    assert _make_repo_root(makefile, tmp_path) == str(tmp_path / "repo")


@pytest.mark.skipif(MAKE is None, reason="需要 GNU make")
def test_staged_copy_repo_root_override_wins(tmp_path: Path) -> None:
    """暂存工程（深 5 层）只要在 include 前给出 REPO_ROOT，就覆盖默认推导。"""
    repo = tmp_path / "repo"
    staged = repo / "out" / "e1" / "staged" / "counter" / "counter__x"
    staged.mkdir(parents=True)
    (repo / "examples").mkdir(parents=True)
    (repo / "scripts").mkdir()
    (repo / "scripts" / "check_results.py").write_text("# stub\n", encoding="utf-8")
    shutil.copy(EXAMPLES / "common.mk", repo / "examples" / "common.mk")

    makefile = _make_harness(
        staged / "Makefile",
        "ROOT := $(patsubst %/,%,$(dir $(abspath $(lastword $(MAKEFILE_LIST)))))\n"
        "REPO_ROOT := $(abspath $(ROOT)/../../../../..)\n"
        "COCOTB_TOPLEVEL := counter\n"
        "DEFAULT_TEST_MODULE := counter_test\n"
        "include $(REPO_ROOT)/examples/common.mk\n" + MAKE_TAIL,
    )
    assert _make_repo_root(makefile, tmp_path) == str(repo)
    # ?= 不覆盖调用方在 include 之前给出的值（否则 staged 工程又会解析到 out/e1/staged）
    assert "$(ROOT)/../../../../.." not in (repo / "examples" / "common.mk").read_text(
        encoding="utf-8"
    )


# ---------------------------------------------------------------- artifact 命名


@pytest.mark.parametrize(
    "raw",
    ["my design", "设计A", "a/b", "a:b*c?", "  spaced  ", "…", "a\\b"],
)
def test_artifact_name_sanitizes_illegal_characters(raw: str) -> None:
    name = artifact_name("cirfix_x", raw, "results")
    assert NAME_PATTERN.match(name), name
    assert name.startswith("cirfix_x_")
    assert name.endswith("_results")
    assert name == artifact_name("cirfix_x", raw, "results"), "同名输入必须稳定"


def test_artifact_name_keeps_legal_names_verbatim() -> None:
    assert artifact_name("fifo", "fifo", "results") == "fifo_fifo_results"
    assert artifact_name("", "rtl.x", "log") == "rtl.x_log"


def test_artifact_name_long_unsafe_input_stays_unique() -> None:
    first = artifact_name("design", "设" * 200, "results")
    second = artifact_name("design", "计" * 200, "results")
    assert first != second, "截断后仍必须唯一（否则不同样本共用一个 artifact 名）"
    assert len(first) <= ARTIFACT_NAME_LIMIT
    assert len(second) <= ARTIFACT_NAME_LIMIT
    assert NAME_PATTERN.match(first) and NAME_PATTERN.match(second)


# ------------------------------------------------------------------ design 名


def test_design_label_follows_spec() -> None:
    assert design_label(EXAMPLES / "fifo", EXAMPLES / "fifo" / "spec.yaml") == "fifo"
    assert (
        design_label(MUX_DIR, MUX_DIR / "spec.yaml") == "cirfix_mux_4_1_kgoliya_buggy1"
    )


def test_design_label_falls_back_instead_of_raising(tmp_path: Path) -> None:
    """坏 spec 只能退化到目录名：回退分支必须是活的（这里曾只捕 OSError/ValueError）。"""
    case = tmp_path / "sample dir"
    case.mkdir()
    (case / "spec.yaml").write_text("design: [unterminated\n", encoding="utf-8")

    assert design_label(case, case / "spec.yaml") == "sample dir"
    assert design_label(case, case / "missing.yaml") == "sample dir"
    assert design_label(case, None) == "sample dir"


def test_worker_runner_design_comes_from_request_spec(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """API worker 的 runner 设计名必须随请求的 spec 变化，不能恒为 "fifo"。"""
    workers = _load_workers()
    captured: dict[str, object] = {}

    def _stub_workflow(deps, requirement, *, run_id, **kwargs):  # noqa: ANN001, ARG001
        captured["deps"] = deps
        return WorkflowResult(run_id=run_id, status=RunStatus.PASSED, state={})

    monkeypatch.setattr(workers, "run_workflow", _stub_workflow)
    env = {"EDA_ALLOW_UNSAFE_NONE": "1"}  # 明确知情降级，免得依赖本机 Docker

    for example_dir, rtl, expected in (
        (EXAMPLES / "fifo", "rtl/fifo.sv", "fifo"),
        (MUX_DIR, "rtl/mux_4to1_case_buggy.v", "cirfix_mux_4_1_kgoliya_buggy1"),
    ):
        captured.clear()
        runner = workers.build_runner(
            store=workers.ArtifactStore(tmp_path / f"artifacts-{expected}"),
            example_dir=example_dir,
            repo_root=ROOT,
            env=env,
            probe_factory=_probe_down,
        )
        outcome = runner(
            workers.RunRequest(
                requirement="跑一遍可见测试集",
                spec="spec.yaml",
                rtl=rtl,
                isolation=IsolationMode.DOCKER,
            ),
            f"api-e15-{expected}",
        )
        assert outcome.status is RunStatus.PASSED, outcome.errors
        deps = captured["deps"]
        assert deps.runner._design == expected


def _load_workers():
    """``app.api.workers`` 里没有额外的补丁依赖，直接 import 即可。"""
    from app.api import workers

    assert workers.__spec__ is not None
    return workers


def _probe_down(_executor=None):  # noqa: ANN001, ANN202
    return DockerProbe(status=ToolStatus.ERROR, detail="daemon not running (test)")


# ------------------------------------------------------------------- 契约闸门


def test_mux_sample_is_structurally_blocked_by_interface_gate() -> None:
    """已知 HIGH：该样本唯一的修复方式会被 ``check_interface_unchanged`` 拒绝。

    这不是"模型修不好"，而是样本缺陷类别与接口闸门冲突。只要这条测试还成立，
    全量统计就必须把它单独计为不可修，不能并进 fix_rate；一旦样本或闸门变了，
    这条会失败，提醒同步更新报告与基线。
    """
    truth = json.loads((MUX_DIR / "truth.json").read_text(encoding="utf-8"))
    assert truth["defect_class"] == "port_width"

    spec = load_spec_yaml(MUX_DIR / "spec.yaml")
    buggy_path = MUX_DIR / truth["buggy"]["path"]
    golden_path = MUX_DIR / truth["golden"]["path"]

    buggy = extract_interface(buggy_path.read_text(encoding="utf-8"))
    golden = extract_interface(golden_path.read_text(encoding="utf-8"))

    # golden 满足 spec；buggy 不满足（out 只有 1 位）
    contract_from_spec(spec).check(golden, require_design_name=False)
    with pytest.raises(PatchRejected) as excinfo:
        contract_from_spec(spec).check(buggy, require_design_name=False)
    assert excinfo.value.code == "INTERFACE_CHANGED"

    # 把 buggy 修成 golden 的端口声明 = 改接口 → 补丁在下发阶段就被拒
    source = buggy_path.read_text(encoding="utf-8")
    search = next(line for line in source.splitlines() if "output reg out" in line)
    replace = search.replace("output reg out", "output reg [3:0] out")
    response = f"<<<<<<< SEARCH\n{search}\n=======\n{replace}\n>>>>>>> REPLACE\n"
    with pytest.raises(PatchRejected) as excinfo:
        apply_model_patch(
            source=source,
            response=response,
            spec=spec,
            rtl_name=buggy_path.name,
        )
    assert excinfo.value.code == "INTERFACE_CHANGED"


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(pytest.main([__file__, "-q"]))
