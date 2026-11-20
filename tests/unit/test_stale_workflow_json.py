"""陈旧 workflow 摘要防污染单测（E1 第二段）。

背景：``run_workflow`` 在配置/回放失败时以 ``exit=2`` 退出且**不写** JSON。
如果 bench 复用同名旧文件，上一轮的 status/usage 就会被当成本轮结果——
这在 replay 未命中时会把"没跑成"显示成 PASSED（等于伪造 PASS）。
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from bench.e1 import runner as e1_runner
from bench.e1.datasets import BenchSample
from bench.e1.runner import RunContext, read_workflow_payload

REPO_ROOT = Path(__file__).resolve().parents[2]
FIFO = REPO_ROOT / "examples" / "fifo"


def _write(path: Path, payload: dict[str, object]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_read_workflow_payload_missing_file_is_empty(tmp_path: Path) -> None:
    assert read_workflow_payload(tmp_path / "absent.json", "run-1") == {}


def test_read_workflow_payload_rejects_stale_run_id(tmp_path: Path) -> None:
    path = _write(tmp_path / "stale.json", {"run_id": "run-0", "status": "PASSED"})
    assert read_workflow_payload(path, "run-1") == {}


def test_read_workflow_payload_accepts_matching_run_id(tmp_path: Path) -> None:
    payload = {"run_id": "run-1", "status": "PASSED"}
    path = _write(tmp_path / "fresh.json", payload)
    assert read_workflow_payload(path, "run-1") == payload


def test_bench_debug_read_payload_same_guard() -> None:
    """scripts/bench_debug.py 的同名逻辑必须与 E1 一致（两处都防陈旧文件）。"""
    import importlib.util
    import sys
    import tempfile

    spec = importlib.util.spec_from_file_location(
        "bench_debug_mod", REPO_ROOT / "scripts" / "bench_debug.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # dataclass 解析字符串注解时需要能从 sys.modules 找到模块本身
    sys.modules["bench_debug_mod"] = module
    spec.loader.exec_module(module)

    with tempfile.TemporaryDirectory() as raw:
        tmp = Path(raw)
        assert module._read_payload(tmp / "absent.json", "run-1") == {}
        stale = tmp / "stale.json"
        stale.write_text(json.dumps({"run_id": "run-0", "status": "PASSED"}), encoding="utf-8")
        assert module._read_payload(stale, "run-1") == {}
        fresh = tmp / "fresh.json"
        fresh.write_text(json.dumps({"run_id": "run-1", "status": "FAILED"}), encoding="utf-8")
        assert module._read_payload(fresh, "run-1")["status"] == "FAILED"


def _fifo_sample(root: Path) -> BenchSample:
    example_dir = root / "fifo"
    (example_dir / "rtl").mkdir(parents=True, exist_ok=True)
    shutil.copy2(FIFO / "rtl" / "fifo.sv", example_dir / "rtl" / "fifo.sv")
    spec = example_dir / "spec.yaml"
    shutil.copy2(FIFO / "spec.yaml", spec)
    return BenchSample(
        sample_id="existing::fifo_bug_double",
        dataset="existing",
        design="fifo",
        stratum="fifo",
        operator="off_by_one",
        example_dir=example_dir,
        rtl="rtl/fifo.sv",
        spec=spec,
        visible_test="verification/fifo_test.py",
        visible_tests=7,
        hidden_test=None,
        hidden_tests=None,
        seed=20261112,
    )


def test_run_once_removes_stale_json_and_reports_unknown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """子进程 exit=2 且不写 JSON 时，本轮结果必须是 UNKNOWN，不能读到上一轮的 PASSED。"""
    from bench.e1 import datasets as e1_datasets

    monkeypatch.setattr(e1_runner, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(e1_datasets, "REPO_ROOT", tmp_path)
    sample = _fifo_sample(tmp_path)
    ctx = RunContext(
        dataset="existing",
        model="fake-model",
        mode="replay",
        record_dir=tmp_path / "records",
        out_dir=tmp_path / "out",
        session="s1",
        max_retries=0,
        timeout_s=30.0,
    )
    # 真实路径由 run_once 用 slug(sample_id) 拼出，这里按同样的规则先放一份旧结果
    from bench.e1.runner import slug

    json_path = (
        ctx.out_dir / "e1" / ctx.dataset / ctx.model_slug / ctx.session
        / f"{slug(sample.sample_id)}-r1.json"
    )
    _write(json_path, {"run_id": "run-from-last-week", "status": "PASSED", "report": {}})

    seen: dict[str, object] = {}

    def fake_run(argv, **kwargs):  # noqa: ANN001, ANN003 - 模拟子进程
        seen["json_exists_before_child"] = json_path.exists()
        return subprocess.CompletedProcess(argv, 2, "", "LLMUnavailableError: replay 未命中")

    monkeypatch.setattr(e1_runner.subprocess, "run", fake_run)
    entry = e1_runner.run_once(ctx, sample, 1)

    assert seen["json_exists_before_child"] is False, "旧 JSON 必须在子进程启动前被删除"
    assert entry["status"] == "UNKNOWN"
    assert entry["rounds"] == -1
    assert entry["visible_pass"] is False
    assert any("没有产出 JSON" in str(item) for item in entry["notes"])
