"""批次 token 总预算（E1.7 / H 步）。

守住的口径：

* 计费 = ``tokens_in + tokens_out``，``reasoning_tokens`` 是 completion 的子集，不重复计；
* **失败运行同样计费**（token 已经花在端点上，修好与否不影响账单）；
* 拿不到 usage 的运行不猜数字，只记 ``unknown_runs``；
* 达上限停止领新样本；80% 只告警一次；上限与已用量必须写进结果元数据。
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
BENCH_DEBUG = REPO_ROOT / "scripts" / "bench_debug.py"


def _entry(
    *,
    tokens_in: int | None = 100,
    tokens_out: int | None = 20,
    reasoning: int | None = 5,
    status: str = "PASSED",
) -> dict[str, object]:
    return {
        "status": status,
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "reasoning_tokens": reasoning,
    }


def test_charge_uses_input_plus_output_only() -> None:
    from bench.e1.budget import TokenBudget

    budget = TokenBudget(limit=1000)
    charged = budget.charge(_entry(tokens_in=100, tokens_out=20, reasoning=70))

    # reasoning 已包含在 completion 里：再计一次会把预算虚增
    assert charged == 120
    assert budget.used == 120
    assert budget.charged_runs == 1
    assert budget.unknown_runs == 0


def test_failed_runs_are_still_charged() -> None:
    from bench.e1.budget import TokenBudget

    budget = TokenBudget(limit=1000)
    budget.charge(_entry(tokens_in=30, tokens_out=10, status="UNKNOWN"))

    assert budget.used == 40
    assert budget.charged_from_failed_runs == 1


def test_completed_failed_run_is_not_counted_as_failed_call() -> None:
    """status=FAILED 是“跑完了但没修好”：真实用量，但不是失败调用。"""
    from bench.e1.budget import TokenBudget

    budget = TokenBudget(limit=1000)
    budget.charge(_entry(status="FAILED"))

    assert budget.charged_from_failed_runs == 0
    assert budget.used == 120


def test_missing_usage_is_not_estimated() -> None:
    from bench.e1.budget import TokenBudget

    budget = TokenBudget(limit=1000)
    assert budget.charge(_entry(tokens_in=None, tokens_out=None)) == 0
    assert budget.used == 0
    assert budget.unknown_runs == 1


def test_partial_usage_charges_only_known_side() -> None:
    from bench.e1.budget import TokenBudget

    budget = TokenBudget(limit=1000)
    assert budget.charge(_entry(tokens_in=None, tokens_out=7)) == 7
    assert budget.unknown_runs == 0


def test_exhausted_only_when_limit_is_set_and_reached() -> None:
    from bench.e1.budget import TokenBudget

    unlimited = TokenBudget(None)
    unlimited.charge(_entry(tokens_in=10**9, tokens_out=10**9))
    assert unlimited.exhausted is False
    assert unlimited.stop_reason() is None
    assert unlimited.ratio is None

    budget = TokenBudget(limit=100)
    budget.charge(_entry(tokens_in=60, tokens_out=39))
    assert budget.exhausted is False
    budget.charge(_entry(tokens_in=1, tokens_out=0))
    assert budget.exhausted is True
    reason = budget.stop_reason()
    assert reason is not None and "--max-total-tokens=100" in reason


def test_warning_fires_once_at_eighty_percent() -> None:
    from bench.e1.budget import TokenBudget

    budget = TokenBudget(limit=100)
    budget.charge(_entry(tokens_in=79, tokens_out=0))
    assert budget.warning() is None

    budget.charge(_entry(tokens_in=1, tokens_out=0))
    first = budget.warning()
    assert first is not None and "80%" in first
    assert budget.warning() is None  # 只告警一次


def test_non_positive_limit_is_rejected() -> None:
    from bench.e1.budget import TokenBudget

    with pytest.raises(ValueError, match="正整数"):
        TokenBudget(limit=0)
    with pytest.raises(ValueError, match="正整数"):
        TokenBudget(limit=-1)


def test_to_dict_records_budget_and_usage() -> None:
    from bench.e1.budget import TokenBudget

    budget = TokenBudget(limit=200)
    budget.charge(_entry(tokens_in=100, tokens_out=50))
    budget.charge(_entry(tokens_in=None, tokens_out=None))
    payload = budget.to_dict()

    assert payload["max_total_tokens"] == 200
    assert payload["tokens_used"] == 150
    assert payload["token_budget_ratio"] == 0.75
    assert payload["token_budget_warned"] is False
    assert payload["token_budget_charged_runs"] == 1
    assert payload["token_budget_unknown_runs"] == 1


def _bench_debug():
    spec = importlib.util.spec_from_file_location("bench_debug_budget", BENCH_DEBUG)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_cli_default_is_unlimited_and_positive_values_only() -> None:
    module = _bench_debug()
    base = ["--mode", "replay"]

    assert module._parse_args(base).max_total_tokens is None
    assert module._parse_args([*base, "--max-total-tokens", "5000"]).max_total_tokens == 5000

    with pytest.raises(SystemExit) as excinfo:
        module._parse_args([*base, "--max-total-tokens", "0"])
    assert excinfo.value.code == 2


class _Sample:
    """run_dataset 只需要的最小样本接口（不碰真实 EDA）。"""

    def __init__(self, name: str, root: Path) -> None:
        self.sample_id = name
        self.design = "fifo"
        self.tier = "fixable"
        self.stratum = "logic"
        self.operator = "off_by_one"
        self.example_dir = root
        self.rtl = "fifo.sv"

    def describe(self) -> dict[str, object]:
        return {
            "sample_id": self.sample_id,
            "design": self.design,
            "tier": self.tier,
            "stratum": self.stratum,
            "operator": self.operator,
        }


def test_run_dataset_stops_taking_new_samples_when_budget_exhausted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """达上限后：已开始的样本跑完，不再领取新样本，结果标 incomplete。"""
    from bench.e1 import runner

    (tmp_path / "fifo.sv").write_text("module fifo; endmodule\n", encoding="utf-8")
    samples = [_Sample("s1", tmp_path), _Sample("s2", tmp_path)]
    starts: list[str] = []

    def fake_run_once(ctx, sample, index):  # noqa: ANN001, ANN202
        starts.append(sample.sample_id)
        return {
            **sample.describe(),
            "run": index,
            "status": "PASSED",
            "visible_pass": True,
            "hidden_pass": True,
            "rounds": 1,
            "llm_calls": 1,
            "tokens_in": 100,
            "tokens_out": 0,
            "reasoning_tokens": 0,
            "notes": [],
            "rtl_checksum_before": "a",
            "rtl_checksum_after": "a",
            "rejection_codes": [],
            "patches": {"accepted": 1, "edit_ratio": 0.01},
        }

    monkeypatch.setattr(runner, "load_dataset", lambda dataset, include_extras=False: samples)
    monkeypatch.setattr(runner, "run_once", fake_run_once)
    monkeypatch.setattr(runner, "_tool_version", lambda name: None)

    ctx = runner.RunContext(
        dataset="existing",
        model="m",
        mode="replay",
        record_dir=tmp_path / "records",
        out_dir=tmp_path / "out",
        session="t",
        max_total_tokens=150,
    )
    result = runner.run_dataset(ctx, runs=2)

    # s1 的两轮都跑完（2×100 = 200 > 150），s2 一轮都没开始
    assert starts == ["s1", "s1"]
    assert len(result["samples"]) == 2
    assert result["incomplete"] is True
    assert "--max-total-tokens=150" in str(result["incomplete_reason"])
    assert result["max_total_tokens"] == 150
    assert result["tokens_used"] == 200


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(pytest.main([__file__, "-q"]))
