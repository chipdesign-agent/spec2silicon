"""B 项：录制目录按模型隔离（不同模型绝不共用/复用对方的响应）。"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

from app.agent.llm import StructuredLLM
from app.agent.recording import RecordingClient, ReplayClient
from app.errors import LLMUnavailableError

REPO_ROOT = Path(__file__).resolve().parents[2]


def _bench_debug():
    spec = importlib.util.spec_from_file_location(
        "bench_debug_records", REPO_ROOT / "scripts" / "bench_debug.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["bench_debug_records"] = module
    spec.loader.exec_module(module)
    return module


class _StubLLM(StructuredLLM):
    """最小可用的模型桩：固定返回一段补丁文本。"""

    name = "stub"

    def __init__(self, text: str) -> None:
        self._text = text
        self.last_usage: dict[str, int] = {"tokens_in": 10, "tokens_out": 5}

    def generate(self, *, prompt: str, hint: str = "") -> str:
        return self._text


def test_two_models_get_different_record_dirs(tmp_path: Path) -> None:
    module = _bench_debug()
    a = module.records_for_model(tmp_path, "deepseek-v4.1-flash")
    b = module.records_for_model(tmp_path, "qwen4-max")
    assert a != b
    assert a.parent == b.parent == tmp_path
    assert a.name == "deepseek-v4.1-flash"
    assert b.name == "qwen4-max"


def test_record_dir_requires_model(tmp_path: Path) -> None:
    module = _bench_debug()
    with pytest.raises(ValueError):
        module.records_for_model(tmp_path, "")
    with pytest.raises(ValueError):
        module.records_for_model(tmp_path, None)


def test_recording_from_model_a_is_not_replayed_by_model_b(tmp_path: Path) -> None:
    """用 A 录的响应，B 回放必须失败——否则两个模型的数字会互相污染。"""
    dir_a = _bench_debug().records_for_model(tmp_path, "model-a")
    dir_b = _bench_debug().records_for_model(tmp_path, "model-b")

    recorder = RecordingClient(_StubLLM("patch-from-a"), dir_a, model="model-a")
    prompt = "修一下这个 RTL"
    recorder.generate(prompt=prompt)
    assert len(list(dir_a.glob("*.json"))) == 1

    # 同目录换模型：replay 必须拒绝（录制里的 model 与当前配置不符）
    with pytest.raises(LLMUnavailableError) as excinfo:
        ReplayClient(dir_a, model="model-b").generate(prompt=prompt)
    assert "另一个模型" in str(excinfo.value)

    # 模型 B 自己的目录是空的：不可能命中 A 的录制
    dir_b.mkdir(parents=True, exist_ok=True)
    replay_b = ReplayClient(dir_b, model="model-b")
    assert replay_b.available == 0
    with pytest.raises(LLMUnavailableError):
        replay_b.generate(prompt=prompt)
