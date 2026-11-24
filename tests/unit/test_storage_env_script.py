"""``scripts/gen_storage_env.py`` 的非破坏性守卫。

背景：生成脚本会把一段标记块写进仓库根 ``.env``。用户可能在同一文件里放了与存储
无关的凭据（LLM、API token 等）。这里锁死两件事：

* 标记块以外的行必须原样保留（顺序与内容都不变）；
* 重复执行是幂等的，不会把已有口令重新随机化。
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "scripts" / "gen_storage_env.py"


def _load_script(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """以独立模块方式加载脚本，并把两处输出路径改到 tmp_path。"""
    spec = importlib.util.spec_from_file_location("gen_storage_env_under_test", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "STORAGE_ENV_PATH", tmp_path / "docker" / ".env.storage")
    monkeypatch.setattr(module, "ROOT_ENV_PATH", tmp_path / ".env")
    # 脚本打印进度时用 REPO_ROOT 做 relative_to；不一起换会 ValueError
    monkeypatch.setattr(module, "REPO_ROOT", tmp_path)
    # 不依赖宿主 OS/HOME；UNC 在 Windows 与 POSIX 都按绝对路径解析。
    monkeypatch.setattr(
        module,
        "_default_data_root",
        lambda: "//wsl.localhost/Ubuntu/home/test/.local/share/chipdesign-agent/storage",
    )
    return module


def test_root_env_keeps_foreign_lines(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    script = _load_script(monkeypatch, tmp_path)
    foreign = (
        "# 用户手写的其它配置\n"
        "LLM_MODE=record\n"
        "LLM_MODEL=some-model\n"
        "CHIPDESIGN_API_TOKEN=abc123\n"
    )
    (tmp_path / ".env").write_text(foreign, encoding="utf-8")

    assert script.main([]) == 0
    text = (tmp_path / ".env").read_text(encoding="utf-8")

    # 原有行一行不少、顺序不变，且仍在标记块之前
    assert text.startswith(foreign.rstrip("\n"))
    assert script.BLOCK_BEGIN in text and script.BLOCK_END in text
    assert text.index(script.BLOCK_BEGIN) > text.index("CHIPDESIGN_API_TOKEN=abc123")


def test_second_run_is_idempotent(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    script = _load_script(monkeypatch, tmp_path)
    assert script.main([]) == 0
    first = (tmp_path / ".env").read_text(encoding="utf-8")
    secrets_first = (tmp_path / "docker" / ".env.storage").read_text(encoding="utf-8")

    assert script.main([]) == 0
    assert (tmp_path / ".env").read_text(encoding="utf-8") == first
    # 不 --force 时不得重新生成口令（已初始化账号需另行 ALTER USER 后才能换口令）
    assert (tmp_path / "docker" / ".env.storage").read_text(encoding="utf-8") == secrets_first


def test_check_reports_missing_without_writing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    script = _load_script(monkeypatch, tmp_path)
    assert script.main(["--check"]) == 1
    assert not (tmp_path / "docker" / ".env.storage").exists()
    assert not (tmp_path / ".env").exists()
    assert "make storage-env" in capsys.readouterr().out


def test_data_root_requires_an_absolute_path(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    script = _load_script(monkeypatch, tmp_path)
    with pytest.raises(ValueError, match="绝对路径"):
        script._validate_data_root("relative/storage")


def test_data_root_accepts_wsl_unc_without_personal_paths(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    script = _load_script(monkeypatch, tmp_path)
    root = "//wsl.localhost/Ubuntu/home/test/.local/share/chipdesign-agent/storage"
    assert script._validate_data_root(root) == root
