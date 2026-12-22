from pathlib import Path

from scratch.tools.serve_unified_isolated import _isolated_cursor_key


def test_isolated_cursor_key_is_stable(tmp_path: Path) -> None:
    first: dict[str, str] = {}
    second: dict[str, str] = {}
    _isolated_cursor_key(tmp_path, first)
    _isolated_cursor_key(tmp_path, second)
    assert len(first["CDA_IDE_CURSOR_KEY"]) == 64
    assert first == second


def test_isolated_cursor_key_respects_deployment_configuration(tmp_path: Path) -> None:
    env = {"CDA_IDE_CURSOR_KEY": "provided-by-deployment"}
    _isolated_cursor_key(tmp_path, env)
    assert env["CDA_IDE_CURSOR_KEY"] == "provided-by-deployment"
    assert not (tmp_path / "ide-cursor.key").exists()
