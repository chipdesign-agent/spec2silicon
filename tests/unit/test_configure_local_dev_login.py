"""本地开发者凭据配置脚本：交互输入、仓库外落盘与拒绝仓库内路径。"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from app.security.local_account import PASSWORD_HASH_ENV, USERNAME_ENV
from scripts import configure_local_dev_login as configure

FIXTURE_PASSWORD = "unit-test-password"


def test_module_entry_point_help_works_from_repository_root() -> None:
    repo_root = Path(configure.__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, "-m", "scripts.configure_local_dev_login", "--help"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert "--username" in result.stdout


def _stub_passwords(monkeypatch: pytest.MonkeyPatch, values: list[str]) -> None:
    pending = iter(values)
    monkeypatch.setattr(configure.getpass, "getpass", lambda _prompt: next(pending))


def test_script_writes_only_username_mode_and_hash_outside_repo(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    output = tmp_path / "home" / "local-dev-login.env"
    _stub_passwords(monkeypatch, [FIXTURE_PASSWORD, FIXTURE_PASSWORD])

    assert configure.main(["--username", "xtp111", "--output", str(output)]) == 0

    content = output.read_text(encoding="utf-8")
    assert "CDA_AUTH_MODE=local_token" in content
    assert f"{USERNAME_ENV}=xtp111" in content
    assert f"{PASSWORD_HASH_ENV}=scrypt$16384$8$1$" in content
    assert FIXTURE_PASSWORD not in content
    captured = capsys.readouterr()
    assert FIXTURE_PASSWORD not in captured.out + captured.err
    assert "scrypt$" not in captured.out + captured.err


def test_script_refuses_to_write_inside_the_repository_before_prompting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    prompted = False

    def _prompt(_prompt: str) -> str:
        nonlocal prompted
        prompted = True
        return FIXTURE_PASSWORD

    monkeypatch.setattr(configure.getpass, "getpass", _prompt)
    inside_repo = Path(configure.__file__).resolve().parents[1] / ".local-dev-login.env"

    with pytest.raises(SystemExit) as excinfo:
        configure.main(["--username", "xtp111", "--output", str(inside_repo)])

    assert excinfo.value.code == 2
    assert not prompted
    assert not inside_repo.exists()


def test_script_does_not_overwrite_existing_credentials_without_replace(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    output = tmp_path / "local-dev-login.env"
    output.write_text("keep-me\n", encoding="utf-8")
    prompted = False

    def _prompt(_prompt: str) -> str:
        nonlocal prompted
        prompted = True
        return FIXTURE_PASSWORD

    monkeypatch.setattr(configure.getpass, "getpass", _prompt)

    with pytest.raises(SystemExit) as excinfo:
        configure.main(["--username", "xtp111", "--output", str(output)])

    assert excinfo.value.code == 2
    assert not prompted
    assert output.read_text(encoding="utf-8") == "keep-me\n"


def test_script_rejects_mismatched_confirmation_without_writing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    output = tmp_path / "local-dev-login.env"
    _stub_passwords(monkeypatch, [FIXTURE_PASSWORD, "different"])

    with pytest.raises(SystemExit) as excinfo:
        configure.main(["--username", "xtp111", "--output", str(output)])

    assert excinfo.value.code == 2
    assert not output.exists()
