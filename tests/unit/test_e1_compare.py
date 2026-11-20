"""E1 对照表与 bench_debug 扩展入口单测（不跑仿真、不调用模型）。"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

from bench.e1.compare import compare, discover, load_result

REPO_ROOT = Path(__file__).resolve().parents[2]
BENCH_DEBUG = REPO_ROOT / "scripts" / "bench_debug.py"


def _result(model: str, dataset: str, *, fix_rate: float = 0.5) -> dict[str, object]:
    return {
        "model": model,
        "dataset": dataset,
        "summary": {
            "runs": 10,
            "samples": 5,
            "fix_rate": fix_rate,
            "fix_rate_wilson": {"low": 0.2, "high": 0.8},
            "pass_at_1": fix_rate,
            "pass_at_k": {"pass@1": fix_rate, "pass@2": None},
            "threshold_rejected_rate": 0.1,
            "format_error_rate": 0.2,
            "locate_hit_rate": 0.6,
            "avg_rounds": 1.5,
            "avg_edit_ratio": 0.08,
            "tokens_in": 1000,
            "tokens_out": 500,
            "cost_usd": None,
            "hidden_overfit_rate": 0.0,
            "capability_failure_runs": 3,
            "capability_failure_rate": 0.3,
            "threshold_rejected_runs": 1,
            "format_error_runs": 2,
            "hidden_overfit_runs": 0,
            "hidden_overfit_samples": [],
            "by_design": {
                "counter": {
                    "runs": 10, "samples": 5, "fixed_runs": 5,
                    "fix_rate": fix_rate, "wilson_low": 0.2, "wilson_high": 0.8,
                }
            },
            "by_operator": {
                "boundary_pm1": {
                    "runs": 10, "samples": 5, "fixed_runs": 5,
                    "fix_rate": fix_rate, "wilson_low": 0.2, "wilson_high": 0.8,
                }
            },
        },
    }


def test_compare_renders_overall_and_layers() -> None:
    text = compare([
        _result("deepseek-chat", "mutants"),
        _result("qwen-max", "cirfix", fix_rate=0.25),
    ])
    assert "# E1 多模型对照" in text
    assert "deepseek-chat" in text and "qwen-max" in text
    assert "| 总体 |" not in text  # 标题是 markdown 二级标题，不是表格行
    assert "## 总体" in text
    assert "[0.200, 0.800]" in text
    assert "boundary_pm1" in text
    assert "## 可见通过但隐藏失败" in text
    assert "* 无" in text


def test_compare_renders_parallel_rate_section() -> None:
    """并列口径必须与主口径并排出现，且不能覆盖主口径的 fix_rate。"""
    result = _result("qwen4-max", "mutants")
    summary = result["summary"]
    summary["fix_rate_excluding_threshold"] = 0.75  # type: ignore[index]
    summary["fix_rate_excluding_threshold_wilson"] = {"low": 0.5, "high": 0.9}  # type: ignore[index]
    summary["fix_rate_excluding_threshold_denominator"] = 8  # type: ignore[index]
    text = compare([result])
    assert "## 主口径 vs 并列口径" in text
    # 主口径仍是 0.500（未被并列口径覆盖），并列口径单独一行给出 0.750 / 分母 8
    assert "| 0.500 |" in text
    assert "0.750" in text
    assert "[0.500, 0.900]" in text
    parallel = text.split("## 主口径 vs 并列口径")[1].split("##")[0]
    assert "| 8 |" in parallel


def test_compare_lists_overfit_samples() -> None:
    result = _result("deepseek-chat", "mutants")
    result["summary"]["hidden_overfit_samples"] = ["mutants::counter__x_01"]  # type: ignore[index]
    text = compare([result])
    assert "mutants::counter__x_01" in text


def test_compare_handles_missing_fields() -> None:
    text = compare([{"model": None, "dataset": None, "summary": {}}])
    assert "| - | - |" in text


def test_discover_prefers_explicit_inputs(tmp_path: Path) -> None:
    explicit = tmp_path / "BENCH_x.json"
    explicit.write_text(json.dumps(_result("m", "mutants")), encoding="utf-8")
    assert discover([explicit], tmp_path) == [explicit]


def test_discover_scans_directory(tmp_path: Path) -> None:
    first = tmp_path / "BENCH_a.json"
    second = tmp_path / "BENCH_b.json"
    other = tmp_path / "notes.json"
    for path in (first, second, other):
        path.write_text("{}", encoding="utf-8")
    assert discover(None, tmp_path) == [first, second]
    assert load_result(first) == {}


# --------------------------------------------------------------------- CLI 入口


def _bench_debug():
    spec = importlib.util.spec_from_file_location("bench_debug_entry", BENCH_DEBUG)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_bench_debug_defaults_stay_phase55() -> None:
    module = _bench_debug()
    args = module._parse_args(["--mode", "replay"])
    assert args.dataset == "existing"
    assert args.out is None  # 由 main 决定写 BENCH_DEBUG.json
    assert args.model is None and args.base_url is None
    assert args.max_live_calls == 60


def test_bench_debug_accepts_e1_flags() -> None:
    module = _bench_debug()
    args = module._parse_args(
        [
            "--mode", "live",
            "--dataset", "cirfix",
            "--model", "deepseek-chat",
            "--base-url", "https://example.invalid/v1",
            "--runs", "3",
            "--max-live-calls", "7",
            "--limit", "2",
        ]
    )
    assert args.dataset == "cirfix"
    assert args.model == "deepseek-chat"
    assert args.max_live_calls == 7
    assert args.limit == 2


def test_e1_refuses_when_repo_has_dotenv(monkeypatch: pytest.MonkeyPatch) -> None:
    module = _bench_debug()
    monkeypatch.setattr(module, "_repo_dotenv_present", lambda: True)
    code = module.main(
        ["--mode", "replay", "--dataset", "cirfix", "--model", "m", "--runs", "1"]
    )
    assert code == 1


def test_e1_requires_model(monkeypatch: pytest.MonkeyPatch) -> None:
    module = _bench_debug()
    monkeypatch.setattr(module, "_repo_dotenv_present", lambda: False)
    monkeypatch.delenv("LLM_MODEL", raising=False)
    code = module.main(["--mode", "replay", "--dataset", "mutants", "--runs", "1"])
    assert code == 2
