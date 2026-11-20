"""工具包镜像锁与构建上下文的单元测试定义。

全部是纯函数与临时目录操作：不下载、不构建、不启动任何 EDA 工具。
* 锁文件只做结构校验，任何占位值/裸标签/非 https 地址都必须被拒；
* 构建上下文由锁机械生成，重复执行只能复用相同内容，不允许覆盖不同内容；
* ``versions.json`` 比对与清单哈希使用同一套规范化规则，两侧可比。
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from app.errors import ArtifactIntegrityError, ConfigurationError
from app.runtime.workspace import repository_root
from app.tools.eda.bundle import (
    VERSION_COMMANDS,
    VERSION_TOOLS,
    ToolchainLock,
    canonical_versions,
    compare_versions,
    load_toolchain_lock,
    main,
    manifest_sha256,
    prepare_build_context,
    render_install_script,
    render_probe_script,
    verify_versions_file,
)

ROOT = repository_root()
ZERO = "0" * 64


def _digest(seed: str) -> str:
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()


def _packages() -> list[dict[str, Any]]:
    return [
        {
            "name": "yosys",
            "version": "0.40",
            "kind": "deb",
            "url": "https://example.com/upstream/yosys_0.40_amd64.deb",
            "sha256": _digest("yosys"),
        },
        {
            "name": "sby",
            "version": "0.40",
            "kind": "deb",
            "url": "https://example.com/upstream/sby_0.40_amd64.deb",
            "sha256": _digest("sby"),
        },
        {
            "name": "z3",
            "version": "4.13.0",
            "kind": "deb",
            "url": "https://example.com/upstream/z3_4.13.0_amd64.deb",
            "sha256": _digest("z3"),
        },
        {
            "name": "openroad",
            "version": "2.0",
            "kind": "tarball",
            "url": "https://example.com/upstream/openroad-2.0-linux-amd64.tar.gz",
            "sha256": _digest("openroad"),
            "strip_components": 1,
        },
        {
            "name": "klayout",
            "version": "0.29.0",
            "kind": "tarball",
            "url": "https://example.com/upstream/klayout-0.29.0-linux-amd64.tar.gz",
            "sha256": _digest("klayout"),
            "strip_components": 1,
        },
        {
            "name": "node",
            "version": "20.11.0",
            "kind": "tarball",
            "url": "https://example.com/upstream/node-v20.11.0-linux-x64.tar.xz",
            "sha256": _digest("node"),
            "strip_components": 1,
        },
        {
            "name": "netlistsvg",
            "version": "1.0.2",
            "kind": "tarball",
            "url": "https://example.com/upstream/netlistsvg-1.0.2-node_modules.tar.gz",
            "sha256": _digest("netlistsvg"),
        },
    ]


def _provides() -> dict[str, list[str]]:
    return {
        "yosys": ["yosys"],
        "sby": ["sby", "yosys"],
        "z3": ["z3"],
        "slang": ["yosys"],
        "openroad": ["openroad"],
        "klayout": ["klayout"],
        "netlistsvg": ["node", "netlistsvg"],
    }


def _versions() -> dict[str, str]:
    return {
        "yosys": "Yosys 0.40 (git sha1 0000, g++ 13.2.0)",
        "sby": "SBY 0.40",
        "z3": "Z3 version 4.13.0 - 64 bit",
        "slang": "yosys-slang plugin loaded",
        "openroad": "OpenROAD v2.0",
        "klayout": "KLayout 0.29.0",
        "netlistsvg": "1.0.2",
    }


def _payload() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "platform": "linux/amd64",
        "base_image": f"ubuntu:24.04@sha256:{_digest('ubuntu')}",
        "packages": _packages(),
        "provides": _provides(),
        "versions": _versions(),
        "notes": "单元测试用锁，不是真实上游包。",
    }


def _write_lock(tmp_path: Path, payload: dict[str, Any]) -> Path:
    path = tmp_path / "toolchain.lock.json"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


def _load(tmp_path: Path, payload: dict[str, Any]) -> ToolchainLock:
    return load_toolchain_lock(_write_lock(tmp_path, payload))


def _patch(payload: dict[str, Any], index: int, **changes: Any) -> dict[str, Any]:
    payload["packages"][index] = {**payload["packages"][index], **changes}
    return payload


def test_valid_lock_loads_all_seven_tools(tmp_path: Path) -> None:
    lock = _load(tmp_path, _payload())
    assert tuple(lock.provides) == VERSION_TOOLS
    assert tuple(lock.versions) == VERSION_TOOLS
    assert lock.platform == "linux/amd64"


def test_repository_example_lock_is_rejected() -> None:
    """示例锁带全零摘要与占位版本，必须原样被拒，防止被当成可用锁。"""
    with pytest.raises(ConfigurationError) as excinfo:
        load_toolchain_lock(ROOT / "docker" / "tools" / "toolchain.lock.example.json")
    assert "结构校验" in excinfo.value.message


def test_missing_lock_points_at_example(tmp_path: Path) -> None:
    with pytest.raises(ConfigurationError) as excinfo:
        load_toolchain_lock(tmp_path / "absent.json")
    assert "toolchain.lock.example.json" in excinfo.value.message


def test_unknown_field_and_missing_section_are_rejected(tmp_path: Path) -> None:
    extra = _payload()
    extra["suffixes"] = [".deb"]
    with pytest.raises(ConfigurationError):
        _load(tmp_path, extra)

    missing = _payload()
    missing.pop("provides")
    with pytest.raises(ConfigurationError):
        _load(tmp_path, missing)


def test_zero_sha256_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ConfigurationError):
        _load(tmp_path, _patch(_payload(), 0, sha256=ZERO))


def test_base_image_must_be_pinned_and_not_latest(tmp_path: Path) -> None:
    for base in ("ubuntu:24.04", f"ubuntu:latest@sha256:{_digest('ubuntu')}"):
        payload = dict(_payload(), base_image=base)
        with pytest.raises(ConfigurationError):
            _load(tmp_path, payload)


@pytest.mark.parametrize(
    "url",
    [
        "http://example.com/upstream/yosys_0.40_amd64.deb",
        "https://example.com/upstream/yosys 0.40.deb",
        "https://example.com/upstream/yosys_0.40.deb;id",
        'https://example.com/upstream/yosys_0.40".deb',
        "https://example.com/upstream/yosys_0.40.zip",
    ],
)
def test_package_url_must_be_pinned_https(tmp_path: Path, url: str) -> None:
    with pytest.raises(ConfigurationError):
        _load(tmp_path, _patch(_payload(), 0, url=url))


def test_deb_rejects_strip_components(tmp_path: Path) -> None:
    with pytest.raises(ConfigurationError):
        _load(tmp_path, _patch(_payload(), 0, strip_components=1))


def test_kind_must_match_url_suffix(tmp_path: Path) -> None:
    as_tarball = _patch(
        _payload(), 0, kind="tarball", url="https://example.com/a/yosys.deb"
    )
    with pytest.raises(ConfigurationError):
        _load(tmp_path, as_tarball)

    as_deb = _patch(
        _payload(), 3, kind="deb",
        url="https://example.com/a/openroad.tar.gz", strip_components=0,
    )
    with pytest.raises(ConfigurationError):
        _load(tmp_path, as_deb)


def test_provides_must_cover_every_tool_and_known_packages(tmp_path: Path) -> None:
    missing = _payload()
    missing["provides"].pop("slang")
    with pytest.raises(ConfigurationError):
        _load(tmp_path, missing)

    unknown = _payload()
    unknown["provides"]["slang"] = ["slang-plugin"]
    with pytest.raises(ConfigurationError):
        _load(tmp_path, unknown)

    empty = _payload()
    empty["provides"]["z3"] = []
    with pytest.raises(ConfigurationError):
        _load(tmp_path, empty)


def test_versions_must_be_exactly_seven_real_values(tmp_path: Path) -> None:
    for mutate in (
        lambda v: v.pop("klayout"),
        lambda v: v.update({"abc": "1.0"}),
        lambda v: v.update({"z3": "latest"}),
        lambda v: v.update({"z3": " 4.13.0 "}),
        lambda v: v.update({"z3": "4.13\n0"}),
    ):
        payload = _payload()
        mutate(payload["versions"])
        with pytest.raises(ConfigurationError):
            _load(tmp_path, payload)


def test_duplicate_package_names_are_rejected(tmp_path: Path) -> None:
    with pytest.raises(ConfigurationError):
        _load(tmp_path, _patch(_payload(), 1, name="yosys"))


def test_canonical_versions_is_order_independent() -> None:
    versions = _versions()
    reversed_versions = dict(reversed(list(versions.items())))
    assert canonical_versions(versions) == canonical_versions(reversed_versions)
    assert manifest_sha256(versions) == manifest_sha256(reversed_versions)

    blob = canonical_versions(versions)
    assert blob.endswith(b"\n") and not blob.endswith(b"\n\n")
    assert b'": ' not in blob and b'", "' not in blob


def test_compare_versions_tolerates_outer_whitespace_and_rejects_drift() -> None:
    expected = _versions()
    actual = {name: f"  {value}  " for name, value in expected.items()}
    compare_versions(expected, actual)

    drifted = dict(expected, z3="Z3 version 4.14.0 - 64 bit")
    with pytest.raises(ConfigurationError) as excinfo:
        compare_versions(expected, drifted)
    assert excinfo.value.context["tools"] == ["z3"]


def test_compare_versions_rejects_incomplete_key_sets() -> None:
    expected = _versions()
    shortened = {name: value for name, value in expected.items() if name != "sby"}
    with pytest.raises(ConfigurationError):
        compare_versions(expected, shortened)
    with pytest.raises(ConfigurationError):
        compare_versions(expected, dict(expected, extra="1.0"))
    with pytest.raises(ConfigurationError):
        compare_versions(shortened, expected)


def test_prepare_build_context_is_idempotent_and_conflict_safe(tmp_path: Path) -> None:
    lock = _load(tmp_path, _payload())
    out = tmp_path / "context"
    first = prepare_build_context(lock, out)
    assert first["BASE_IMAGE"] == lock.base_image
    assert first["MANIFEST_SHA256"] == manifest_sha256(lock.versions)
    assert prepare_build_context(lock, out) == first

    expected_file = out / "versions.expected.json"
    assert expected_file.read_bytes() == canonical_versions(lock.versions)
    assert (out / "manifest.sha256").read_text(encoding="utf-8").strip() == first["MANIFEST_SHA256"]

    install = out / "install.sh"
    install.write_text("#!/bin/sh\n", encoding="utf-8")
    with pytest.raises(ArtifactIntegrityError):
        prepare_build_context(lock, out)


def test_install_script_is_mechanical(tmp_path: Path) -> None:
    lock = _load(tmp_path, _payload())
    script = render_install_script(lock)
    for package in lock.packages:
        assert script.count(f"fetch '{package.name}'") == 1
        assert script.count(f"'{package.sha256}'") == 1
    assert script.count("fetch '") == len(lock.packages)
    # 校验只出现在 fetch() 里一次，所有包都必须经过同一个校验点。
    assert script.count("sha256sum -c -") == 1
    assert script.count("dpkg -i") == 3
    assert "tar -xzf" in script and "--strip-components=1" in script
    assert "tar -xJf" in script
    for forbidden in ("&&", "||", "$(", "`", "eval"):
        assert forbidden not in script


def test_probe_script_uses_fixed_command_table() -> None:
    script = render_probe_script()
    assert "subprocess.run(" in script and "timeout=60" in script
    assert 'sort_keys=True, separators=(",", ":")' in script
    assert '"/opt/eda-tools/versions.json"' in script
    for name, argv in VERSION_COMMANDS.items():
        assert f'"{name}": [' in script
        assert json.dumps(argv[0]) in script
    assert "INFRA_FAULT" in script


def test_verify_versions_file_returns_manifest_hash(tmp_path: Path) -> None:
    lock = _load(tmp_path, _payload())
    good = tmp_path / "versions.json"
    good.write_bytes(canonical_versions(lock.versions))
    assert verify_versions_file(lock, good) == manifest_sha256(lock.versions)

    bad = tmp_path / "drifted.json"
    bad.write_bytes(canonical_versions(dict(lock.versions, sby="SBY 0.41")))
    with pytest.raises(ConfigurationError):
        verify_versions_file(lock, bad)

    for payload in (["1.0"], {**lock.versions, "z3": 4}):
        path = tmp_path / "shape.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        with pytest.raises(ConfigurationError):
            verify_versions_file(lock, path)


def test_cli_check_emits_only_two_values(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _write_lock(tmp_path, _payload())
    assert main(["check", "--lock", str(path)]) == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert len(lines) == 2
    assert lines[0].startswith("BASE_IMAGE=ubuntu:24.04@sha256:")
    assert lines[1] == f"MANIFEST_SHA256={manifest_sha256(_versions())}"


def test_cli_reports_usage_error_for_bad_lock(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _write_lock(tmp_path, _patch(_payload(), 0, sha256=ZERO))
    assert main(["prepare", "--lock", str(path), "--out", str(tmp_path / "out")]) == 2
    assert "用法错误" in capsys.readouterr().err
    assert not (tmp_path / "out").exists()
