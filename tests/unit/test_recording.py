"""录制/回放测试：指纹只由输入决定，已写下的录制绝不覆盖，回放不猜不降级。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.agent.llm import ScriptedLLM
from app.agent.recording import (
    Recording,
    RecordingClient,
    ReplayClient,
    call_fingerprint,
    sha256_text,
)
from app.errors import LLMUnavailableError

PROMPT = "把需求整理成 DesignSpec"


def _record(tmp_path: Path, responses: list[str], *, model: str = "m1") -> RecordingClient:
    return RecordingClient(ScriptedLLM(responses), tmp_path / "records", model=model)


class _BudgetedLLM:
    """带 max_tokens / timeout_s / finish_reason 的假内层客户端（不是真实模型）。"""

    def __init__(
        self,
        text: str = "ok",
        *,
        max_tokens: int = 32768,
        timeout_s: float = 120.0,
        finish_reason: str = "stop",
        elapsed_s: float | None = 12.5,
    ) -> None:
        self._text = text
        self.max_tokens = max_tokens
        self.timeout_s = timeout_s
        self.last_finish_reason = finish_reason
        self.last_elapsed_s = elapsed_s
        self.last_usage: dict[str, object] = {"prompt_tokens": 11, "completion_tokens": 3}

    def generate(self, *, prompt: str, hint: str = "") -> str:
        return self._text


class _FailingLLM(_BudgetedLLM):
    """端点已经计费但正文不可用（finish_reason=length）的假客户端。"""

    def __init__(self) -> None:
        super().__init__(finish_reason="length")
        self.last_usage = {
            "prompt_tokens": 900,
            "completion_tokens": 4096,
            "completion_tokens_details": {"reasoning_tokens": 4096},
        }

    def generate(self, *, prompt: str, hint: str = "") -> str:
        raise LLMUnavailableError("模型返回空内容", finish_reason="length")


def test_failed_call_usage_reaches_the_outer_client(tmp_path: Path) -> None:
    """E1.7：失败调用的 token 必须累计到录制层（批次总预算的计数来源）。"""
    client = RecordingClient(_FailingLLM(), tmp_path / "records", model="m1")
    with pytest.raises(LLMUnavailableError):
        client.generate(prompt=PROMPT)

    assert client.total_usage["tokens_in"] == 900
    assert client.total_usage["tokens_out"] == 4096
    assert client.total_usage["failed_calls"] == 1
    # 没拿到可用响应：不算成功调用，也不写录制（失败响应没有可回放内容）
    assert client.total_usage["calls"] == 0
    assert not list((tmp_path / "records").glob("*.json"))


def test_fingerprint_depends_on_input_only() -> None:
    first = call_fingerprint(prompt=PROMPT, hint="h")
    assert first == call_fingerprint(prompt=PROMPT, hint="h")
    assert first != call_fingerprint(prompt=PROMPT, hint="h2")
    assert first != call_fingerprint(prompt=PROMPT + " ", hint="h")
    assert len(first) == 64


def test_record_writes_one_file_with_audit_fields(tmp_path: Path) -> None:
    client = _record(tmp_path, ['{"ok": true}'])
    assert client.generate(prompt=PROMPT) == '{"ok": true}'

    files = sorted((tmp_path / "records").glob("*.json"))
    assert len(files) == 1
    assert files[0].stem == call_fingerprint(prompt=PROMPT)
    payload = json.loads(files[0].read_text(encoding="utf-8"))
    assert payload["prompt_sha256"] == sha256_text(PROMPT)
    assert payload["model"] == "m1"
    assert payload["transport"] == "http"
    assert payload["recorded_at"]
    assert payload["version"] == 1
    assert client.recorded == 1
    assert client.reused == 0


def test_record_reuses_existing_recording_without_calling_model(tmp_path: Path) -> None:
    first = _record(tmp_path, ["first"])
    assert first.generate(prompt=PROMPT) == "first"

    second = _record(tmp_path, ["second"])
    assert second.generate(prompt=PROMPT) == "first"
    assert second.reused == 1
    assert second.recorded == 0


def test_record_refuses_to_mix_models(tmp_path: Path) -> None:
    assert _record(tmp_path, ["a"], model="m1").generate(prompt=PROMPT) == "a"
    with pytest.raises(LLMUnavailableError, match="另一个模型"):
        _record(tmp_path, ["b"], model="m2").generate(prompt=PROMPT)


def test_record_detects_tampered_prompt_hash(tmp_path: Path) -> None:
    client = _record(tmp_path, ["a"])
    client.generate(prompt=PROMPT)
    path = client.path_for(prompt=PROMPT)
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["prompt_sha256"] = sha256_text("换掉的输入")
    path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(LLMUnavailableError, match="不一致"):
        _record(tmp_path, ["b"]).generate(prompt=PROMPT)


def test_replay_returns_recorded_response_and_tracks_usage(tmp_path: Path) -> None:
    _record(tmp_path, ["recorded"]).generate(prompt=PROMPT)
    replay = ReplayClient(tmp_path / "records", model="m1")
    assert replay.generate(prompt=PROMPT) == "recorded"
    assert replay.consumed == 1
    assert replay.available == 1
    assert replay.unused() == ()


def test_replay_reports_missing_recording(tmp_path: Path) -> None:
    (tmp_path / "records").mkdir()
    replay = ReplayClient(tmp_path / "records")
    with pytest.raises(LLMUnavailableError) as excinfo:
        replay.generate(prompt=PROMPT)
    assert "录制中没有这次调用" in str(excinfo.value)
    assert excinfo.value.context["available"] == 0


def test_replay_reports_unused_recordings(tmp_path: Path) -> None:
    _record(tmp_path, ["recorded"]).generate(prompt=PROMPT)
    replay = ReplayClient(tmp_path / "records")
    assert replay.consumed == 0
    assert replay.unused() == (call_fingerprint(prompt=PROMPT),)


def test_replay_rejects_model_mismatch(tmp_path: Path) -> None:
    _record(tmp_path, ["recorded"], model="m1").generate(prompt=PROMPT)
    replay = ReplayClient(tmp_path / "records", model="m9")
    with pytest.raises(LLMUnavailableError, match="另一个模型"):
        replay.generate(prompt=PROMPT)


def test_replay_rejects_corrupted_recording(tmp_path: Path) -> None:
    client = _record(tmp_path, ["a"])
    client.generate(prompt=PROMPT)
    client.path_for(prompt=PROMPT).write_text("not json", encoding="utf-8")
    with pytest.raises(LLMUnavailableError, match="不是合法 JSON"):
        ReplayClient(tmp_path / "records").generate(prompt=PROMPT)


def test_recording_from_json_requires_fields() -> None:
    with pytest.raises(LLMUnavailableError, match="缺少必需字段"):
        Recording.from_json('{"fingerprint": "x"}')


def test_record_stores_budget_and_finish_reason(tmp_path: Path) -> None:
    """实际使用的 max_tokens 与 finish_reason 必须落盘（不改指纹算法）。"""
    client = RecordingClient(_BudgetedLLM(), tmp_path / "records", model="m1")
    client.generate(prompt=PROMPT)

    payload = json.loads(client.path_for(prompt=PROMPT).read_text(encoding="utf-8"))
    assert payload["max_tokens"] == 32768
    assert payload["finish_reason"] == "stop"
    assert payload["fingerprint"] == call_fingerprint(prompt=PROMPT)

    replay = ReplayClient(tmp_path / "records", model="m1")
    assert replay.generate(prompt=PROMPT) == "ok"
    assert replay.max_tokens == 32768


def test_legacy_recording_without_budget_fields_still_replays(tmp_path: Path) -> None:
    """2026-11-18 之前的录制没有 max_tokens / finish_reason，回放必须照旧可用。"""
    directory = tmp_path / "records"
    directory.mkdir()
    fingerprint = call_fingerprint(prompt=PROMPT)
    directory.joinpath(f"{fingerprint}.json").write_text(
        json.dumps(
            {
                "fingerprint": fingerprint,
                "prompt_sha256": sha256_text(PROMPT),
                "hint_sha256": sha256_text(""),
                "response": "legacy",
            }
        ),
        encoding="utf-8",
    )

    replay = ReplayClient(directory, model="m1")
    assert replay.generate(prompt=PROMPT) == "legacy"
    assert replay.max_tokens is None


def test_record_with_mixed_budgets_reports_no_single_budget(tmp_path: Path) -> None:
    """回放跨多个预算的录制时不得报出单独一个值（不猜）。"""
    client = RecordingClient(_BudgetedLLM("a"), tmp_path / "records", model="m1")
    client.generate(prompt=PROMPT)
    other = RecordingClient(_BudgetedLLM("b", max_tokens=16384), tmp_path / "records", model="m1")
    other.generate(prompt=PROMPT + "2")

    replay = ReplayClient(tmp_path / "records", model="m1")
    replay.generate(prompt=PROMPT)
    replay.generate(prompt=PROMPT + "2")
    assert replay.max_tokens is None


def test_replay_requires_existing_directory(tmp_path: Path) -> None:
    with pytest.raises(LLMUnavailableError, match="录制目录不存在"):
        ReplayClient(tmp_path / "nope")


def test_record_stores_timeout_and_replay_reads_it_back(tmp_path: Path) -> None:
    """HTTP 读超时也必须落盘：否则回放时无法区分“当时是 120s 还是 300s”。"""
    client = RecordingClient(_BudgetedLLM(timeout_s=300.0), tmp_path / "records", model="m1")
    client.generate(prompt=PROMPT)

    payload = json.loads(client.path_for(prompt=PROMPT).read_text(encoding="utf-8"))
    assert payload["timeout_s"] == 300.0
    # 指纹不受新字段影响
    assert payload["fingerprint"] == call_fingerprint(prompt=PROMPT)

    replay = ReplayClient(tmp_path / "records", model="m1")
    assert replay.generate(prompt=PROMPT) == "ok"
    assert replay.timeout_s == 300.0


def test_legacy_recording_without_timeout_reports_none(tmp_path: Path) -> None:
    """旧录制没有 timeout_s 字段：回放照旧可用，值报 None（不猜）。"""
    directory = tmp_path / "records"
    directory.mkdir()
    fingerprint = call_fingerprint(prompt=PROMPT)
    directory.joinpath(f"{fingerprint}.json").write_text(
        json.dumps(
            {
                "fingerprint": fingerprint,
                "prompt_sha256": sha256_text(PROMPT),
                "hint_sha256": sha256_text(""),
                "response": "legacy",
            }
        ),
        encoding="utf-8",
    )

    replay = ReplayClient(directory, model="m1")
    assert replay.generate(prompt=PROMPT) == "legacy"
    assert replay.timeout_s is None


def test_replay_with_mixed_timeouts_reports_no_single_value(tmp_path: Path) -> None:
    """回放跨多个超时配置的录制时不得报出单独一个值（不猜）。"""
    first = RecordingClient(_BudgetedLLM("a", timeout_s=120.0), tmp_path / "records", model="m1")
    first.generate(prompt=PROMPT)
    second = RecordingClient(_BudgetedLLM("b", timeout_s=300.0), tmp_path / "records", model="m1")
    second.generate(prompt=PROMPT + "2")

    replay = ReplayClient(tmp_path / "records", model="m1")
    replay.generate(prompt=PROMPT)
    replay.generate(prompt=PROMPT + "2")
    assert replay.timeout_s is None


def test_record_stores_elapsed_and_replay_sums_it(tmp_path: Path) -> None:
    """逐调用耗时必须落盘（不进指纹），回放时按录制里的值累加。"""
    first = RecordingClient(
        _BudgetedLLM("a", elapsed_s=12.5), tmp_path / "records", model="m1"
    )
    assert first.generate(prompt=PROMPT) == "a"
    payload = json.loads(first.path_for(prompt=PROMPT).read_text(encoding="utf-8"))
    assert payload["elapsed_s"] == 12.5
    assert payload["fingerprint"] == call_fingerprint(prompt=PROMPT)
    assert first.elapsed_s == 12.5

    ReplayClient(tmp_path / "records", model="m1").generate(prompt=PROMPT)
    second = RecordingClient(
        _BudgetedLLM("b", elapsed_s=7.25), tmp_path / "records", model="m1"
    )
    second.generate(prompt=PROMPT + "2")

    replay = ReplayClient(tmp_path / "records", model="m1")
    replay.generate(prompt=PROMPT)
    replay.generate(prompt=PROMPT + "2")
    assert replay.elapsed_s == pytest.approx(19.75)


def test_legacy_recording_without_elapsed_reports_none(tmp_path: Path) -> None:
    """旧录制没有 elapsed_s：回放照旧可用，耗时报 None（不猜、不当 0）。"""
    directory = tmp_path / "records"
    directory.mkdir()
    fingerprint = call_fingerprint(prompt=PROMPT)
    directory.joinpath(f"{fingerprint}.json").write_text(
        json.dumps(
            {
                "fingerprint": fingerprint,
                "prompt_sha256": sha256_text(PROMPT),
                "hint_sha256": sha256_text(""),
                "response": "legacy",
            }
        ),
        encoding="utf-8",
    )

    replay = ReplayClient(directory, model="m1")
    assert replay.generate(prompt=PROMPT) == "legacy"
    assert replay.elapsed_s is None
