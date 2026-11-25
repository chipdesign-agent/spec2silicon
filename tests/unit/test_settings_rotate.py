"""主密钥轮换命令的护栏：没有数据库也要证明"缺钥/同钥/生产环境"会被拒绝。"""

from __future__ import annotations

import base64
import secrets

import pytest

from app.errors import ConfigurationError
from app.settings.crypto import SECRET_KEY_ENV
from app.settings.rotate import NEW_SECRET_KEY_ENV, cli, resolve_boxes, rotate


def _key() -> str:
    return base64.b64encode(secrets.token_bytes(32)).decode()


def test_both_keys_are_required() -> None:
    with pytest.raises(ConfigurationError, match=SECRET_KEY_ENV):
        resolve_boxes({})
    with pytest.raises(ConfigurationError, match=NEW_SECRET_KEY_ENV):
        resolve_boxes({SECRET_KEY_ENV: _key()})


def test_new_key_must_differ_from_the_old_one() -> None:
    key = _key()
    with pytest.raises(ConfigurationError, match="新旧主密钥相同"):
        resolve_boxes({SECRET_KEY_ENV: key, NEW_SECRET_KEY_ENV: key})


def test_resolve_boxes_returns_distinct_boxes() -> None:
    old, new = resolve_boxes({SECRET_KEY_ENV: _key(), NEW_SECRET_KEY_ENV: _key()})
    assert old.key_id != new.key_id


def test_main_profile_requires_allow_production_before_touching_anything() -> None:
    with pytest.raises(ConfigurationError, match="--allow-production"):
        rotate("main", env={})


def test_missing_database_configuration_is_reported_after_key_checks() -> None:
    env = {SECRET_KEY_ENV: _key(), NEW_SECRET_KEY_ENV: _key()}
    with pytest.raises(ConfigurationError, match="未配置平台数据库"):
        rotate("test", env=env)


def test_cli_returns_two_on_configuration_errors(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # 不读本机 .env，避免把开发者的真实主密钥带进测试。
    monkeypatch.setenv("CHIPDESIGN_ENV_FILE", "")
    for name in (SECRET_KEY_ENV, NEW_SECRET_KEY_ENV):
        monkeypatch.delenv(name, raising=False)
    code = cli(["--profile", "test"])
    captured = capsys.readouterr()
    assert code == 2
    assert SECRET_KEY_ENV in captured.err
    # 只报缺少哪个变量，不输出任何密钥材料。
    assert not any(len(part) >= 40 for part in captured.err.split())
