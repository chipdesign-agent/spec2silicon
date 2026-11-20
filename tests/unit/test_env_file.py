"""``app.runtime.env.load_env_file``：.env 解析只认 KEY=VALUE，且绝不回显值。"""

from __future__ import annotations

from pathlib import Path

from app.runtime.env import env_file_path, load_env_file


def _write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / ".env"
    path.write_text(text, encoding="utf-8")
    return path


def test_parses_basic_pairs_comments_and_blank_lines(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        "# 注释\n\nLLM_MODE=record\n  LLM_MODEL = gpt-x  \n",
    )
    env: dict[str, str] = {}
    applied = load_env_file(path, env=env)
    assert env == {"LLM_MODE": "record", "LLM_MODEL": "gpt-x"}
    assert applied == ["LLM_MODE", "LLM_MODEL"]


def test_strips_export_prefix_and_matching_quotes(tmp_path: Path) -> None:
    path = _write(tmp_path, 'export LLM_BASE_URL="https://example.test/v1"\nLLM_API_KEY=\'sk-x\'\n')
    env: dict[str, str] = {}
    load_env_file(path, env=env)
    assert env["LLM_BASE_URL"] == "https://example.test/v1"
    assert env["LLM_API_KEY"] == "sk-x"


def test_existing_environment_wins_by_default(tmp_path: Path) -> None:
    """命令行 > .env：临时切模式不该被文件里的值顶回去。"""
    path = _write(tmp_path, "LLM_MODE=record\n")
    env = {"LLM_MODE": "replay"}
    applied = load_env_file(path, env=env)
    assert env["LLM_MODE"] == "replay"
    assert applied == []


def test_override_explicitly_replaces(tmp_path: Path) -> None:
    path = _write(tmp_path, "LLM_MODE=record\n")
    env = {"LLM_MODE": "replay"}
    load_env_file(path, env=env, override=True)
    assert env["LLM_MODE"] == "record"


def test_empty_value_is_kept_as_empty(tmp_path: Path) -> None:
    path = _write(tmp_path, "LLM_API_KEY=\n")
    env: dict[str, str] = {}
    load_env_file(path, env=env)
    assert env == {"LLM_API_KEY": ""}


def test_missing_file_is_silent(tmp_path: Path) -> None:
    env: dict[str, str] = {}
    assert load_env_file(tmp_path / "nope.env", env=env) == []
    assert env == {}


def test_malformed_lines_are_ignored(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        "NO_EQUALS_SIGN\n=missing-key\nBAD KEY=v\n1INVALID=x\nGOOD_KEY=ok\n",
    )
    env: dict[str, str] = {}
    applied = load_env_file(path, env=env)
    assert env == {"GOOD_KEY": "ok"}
    assert applied == ["GOOD_KEY"]


def test_utf8_bom_is_not_glued_to_first_key(tmp_path: Path) -> None:
    """PowerShell 5.1 的 Set-Content -Encoding utf8 会写 BOM，不能因此丢掉首行。"""
    path = tmp_path / ".env"
    path.write_bytes("\ufeffLLM_MODE=record\n".encode("utf-8"))
    env: dict[str, str] = {}
    load_env_file(path, env=env)
    assert env == {"LLM_MODE": "record"}


def test_windows_line_endings(tmp_path: Path) -> None:
    path = _write(tmp_path, "LLM_MODE=live\r\nLLM_MODEL=m\r\n")
    env: dict[str, str] = {}
    load_env_file(path, env=env)
    assert env == {"LLM_MODE": "live", "LLM_MODEL": "m"}


def test_returns_key_names_only_never_values(tmp_path: Path) -> None:
    path = _write(tmp_path, "LLM_API_KEY=sk-secret-value\n")
    env: dict[str, str] = {}
    applied = load_env_file(path, env=env)
    assert applied == ["LLM_API_KEY"]
    assert "sk-secret-value" not in " ".join(applied)


def test_env_file_path_defaults_when_unset(monkeypatch) -> None:  # noqa: ANN001
    monkeypatch.delenv("CHIPDESIGN_ENV_FILE", raising=False)
    assert env_file_path("/tmp/project/.env") == Path("/tmp/project/.env")


def test_env_file_path_can_be_disabled(monkeypatch) -> None:  # noqa: ANN001
    """测试/CI 用空值关掉本机 .env，避免真实凭据影响结论。"""
    monkeypatch.setenv("CHIPDESIGN_ENV_FILE", "")
    assert env_file_path("/tmp/project/.env") is None
