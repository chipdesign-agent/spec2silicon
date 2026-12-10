"""企业服务环境分层：进程 > 仓库外凭据 > 仓库 .env，且只返回键名。"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.api.v3.serve import _announce_environment_sources, load_service_environment


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_external_credentials_win_over_repo_env_and_process_wins_over_both(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    external = tmp_path / "home" / "local-dev-login.env"
    _write(repo / ".env", "CDA_AUTH_MODE=oidc\nCDA_LOCAL_DEV_USERNAME=repo-user\nREPO_ONLY=yes\n")
    _write(
        external,
        "CDA_AUTH_MODE=local_token\nCDA_LOCAL_DEV_USERNAME=external-user\nEXTERNAL_ONLY=yes\n",
    )
    env = {"CDA_LOCAL_DEV_USERNAME": "process-user", "PROCESS_ONLY": "yes"}

    loaded = load_service_environment(repo_root=repo, local_dev_env_file=external, env=env)

    assert env["CDA_AUTH_MODE"] == "local_token"
    assert env["CDA_LOCAL_DEV_USERNAME"] == "process-user"
    assert env["EXTERNAL_ONLY"] == "yes"
    assert env["REPO_ONLY"] == "yes"
    assert loaded == [
        ("仓库外本地开发者凭据", ["CDA_AUTH_MODE", "EXTERNAL_ONLY"]),
        ("仓库 .env", ["REPO_ONLY"]),
    ]
    assert all(value not in repr(loaded) for value in env.values())


def test_explicit_env_file_disables_both_default_files(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    external = tmp_path / "external.env"
    explicit = tmp_path / "explicit.env"
    _write(repo / ".env", "REPO_ONLY=yes\n")
    _write(external, "EXTERNAL_ONLY=yes\n")
    _write(explicit, "EXPLICIT_ONLY=yes\n")
    env = {"CHIPDESIGN_ENV_FILE": str(explicit)}

    loaded = load_service_environment(repo_root=repo, local_dev_env_file=external, env=env)

    assert env == {
        "CHIPDESIGN_ENV_FILE": str(explicit),
        "EXPLICIT_ONLY": "yes",
    }
    assert loaded == [("指定环境文件", ["EXPLICIT_ONLY"])]


def test_empty_explicit_env_file_disables_all_file_loading(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    external = tmp_path / "external.env"
    _write(repo / ".env", "REPO_ONLY=yes\n")
    _write(external, "EXTERNAL_ONLY=yes\n")
    env = {"CHIPDESIGN_ENV_FILE": "  "}

    assert load_service_environment(repo_root=repo, local_dev_env_file=external, env=env) == []
    assert env == {"CHIPDESIGN_ENV_FILE": "  "}


def test_missing_external_file_falls_back_to_repo_env(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    _write(repo / ".env", "CDA_AUTH_MODE=none\n")
    env: dict[str, str] = {}

    loaded = load_service_environment(
        repo_root=repo,
        local_dev_env_file=tmp_path / "missing.env",
        env=env,
    )

    assert env == {"CDA_AUTH_MODE": "none"}
    assert loaded == [("仓库 .env", ["CDA_AUTH_MODE"])]


def test_announcement_prints_only_source_labels_and_key_names(
    capsys: pytest.CaptureFixture[str],
) -> None:
    _announce_environment_sources([("仓库外本地开发者凭据", ["CDA_LOCAL_DEV_PASSWORD_HASH"])])

    output = capsys.readouterr().err
    assert "仓库外本地开发者凭据" in output
    assert "CDA_LOCAL_DEV_PASSWORD_HASH" in output
    assert "scrypt$" not in output
