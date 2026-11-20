"""Phase 3.5 E3/E5：LLM 模式与产物来源的诚实标注 + 配置冒烟。

核心断言：缺配置只能是 NOT_CONFIGURED，绝不静默降级；replay 产物不得冒充 live。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.agent.provenance import (
    ENV_API_KEY,
    ENV_BASE_URL,
    ENV_MODE,
    ENV_MODEL,
    ENV_RECORD_DIR,
    LLMProvenance,
    probe_llm_configuration,
)
from app.errors import LLMUnavailableError
from app.models.enums import LLMConfigStatus, LLMMode
from scripts.smoke_llm import EXIT_INVALID, EXIT_NOT_CONFIGURED, EXIT_NOT_LIVE, EXIT_OK
from scripts.smoke_llm import main as smoke_main

SECRET = "sk-do-not-leak-0123456789abcdef"


def test_missing_mode_is_not_configured_and_never_defaults():
    probe = probe_llm_configuration({})

    assert probe.status is LLMConfigStatus.NOT_CONFIGURED
    assert probe.mode is None
    assert probe.missing == (ENV_MODE,)
    assert "不提供默认值" in probe.detail


def test_invalid_mode_is_not_configured():
    probe = probe_llm_configuration({ENV_MODE: "fake"})

    assert probe.status is LLMConfigStatus.NOT_CONFIGURED
    assert "非法" in probe.detail


@pytest.mark.parametrize("mode", ["live", "record"])
def test_live_and_record_require_credentials_without_downgrade(mode: str):
    probe = probe_llm_configuration({ENV_MODE: mode, ENV_API_KEY: SECRET})

    assert probe.status is LLMConfigStatus.NOT_CONFIGURED
    assert probe.missing == (ENV_MODEL,)
    assert "不得自动降级为 replay" in probe.detail


def test_live_with_full_configuration_is_ok_and_never_echoes_key():
    env = {
        ENV_MODE: "live",
        ENV_API_KEY: SECRET,
        ENV_MODEL: "some-model",
        ENV_BASE_URL: "https://llm.example.invalid/v1",
    }

    probe = probe_llm_configuration(env)

    assert probe.status is LLMConfigStatus.OK
    assert probe.provenance is not None
    assert probe.provenance.is_live
    payload = str(probe.as_dict())
    assert SECRET not in payload
    assert "sk-" not in payload, "凭据值绝不能进入报告"


def test_replay_requires_a_recording_source(tmp_path: Path):
    missing_dir = probe_llm_configuration({ENV_MODE: "replay"})
    assert missing_dir.status is LLMConfigStatus.NOT_CONFIGURED
    assert missing_dir.missing == (ENV_RECORD_DIR,)

    nonexistent = probe_llm_configuration(
        {ENV_MODE: "replay"}, record_dir=tmp_path / "no-such-recordings"
    )
    assert nonexistent.status is LLMConfigStatus.NOT_CONFIGURED
    assert "不存在" in nonexistent.detail


def test_replay_with_existing_recording_is_labelled_as_non_live(tmp_path: Path):
    probe = probe_llm_configuration({ENV_MODE: "replay"}, record_dir=tmp_path)

    assert probe.status is LLMConfigStatus.OK
    assert probe.provenance is not None and probe.provenance.is_replay
    assert "非实时推理" in probe.provenance.label()
    assert str(tmp_path) in probe.provenance.label()


def test_replay_provenance_must_carry_recording():
    with pytest.raises(ValueError, match="录制来源"):
        LLMProvenance(mode=LLMMode.REPLAY, client="recorded")


def test_require_live_rejects_replay_claims():
    provenance = LLMProvenance(mode=LLMMode.REPLAY, client="recorded", recording="/tmp/rec")

    with pytest.raises(LLMUnavailableError) as excinfo:
        provenance.require_live(purpose="声称 RTL 由模型实时生成")

    assert excinfo.value.code == "LLM_UNAVAILABLE"
    assert "回放" in excinfo.value.message


def test_require_live_accepts_live_mode():
    LLMProvenance(mode=LLMMode.LIVE, client="openai-compatible").require_live(purpose="生成 RTL")


# --------------------------------------------------------------------- CLI 冒烟


def test_smoke_cli_reports_not_configured_without_key(monkeypatch, capsys):
    for key in (ENV_MODE, ENV_API_KEY, ENV_MODEL, ENV_RECORD_DIR):
        monkeypatch.delenv(key, raising=False)

    code = smoke_main([])

    assert code == EXIT_NOT_CONFIGURED
    output = capsys.readouterr().out
    assert "NOT_CONFIGURED" in output
    assert "不得降级" in output


def test_smoke_cli_rejects_invalid_mode(monkeypatch):
    monkeypatch.setenv(ENV_MODE, "pretend")
    monkeypatch.delenv(ENV_API_KEY, raising=False)

    assert smoke_main([]) == EXIT_INVALID


def test_smoke_cli_refuses_replay_as_live_smoke(monkeypatch, tmp_path: Path):
    monkeypatch.setenv(ENV_MODE, "replay")
    monkeypatch.setenv(ENV_RECORD_DIR, str(tmp_path))
    monkeypatch.delenv(ENV_API_KEY, raising=False)

    assert smoke_main(["--json"]) == EXIT_OK
    assert smoke_main(["--require-live"]) == EXIT_NOT_LIVE


def test_smoke_cli_accepts_complete_live_configuration(monkeypatch, capsys):
    monkeypatch.setenv(ENV_MODE, "live")
    monkeypatch.setenv(ENV_API_KEY, SECRET)
    monkeypatch.setenv(ENV_MODEL, "some-model")

    assert smoke_main(["--require-live"]) == EXIT_OK
    output = capsys.readouterr().out
    assert SECRET not in output