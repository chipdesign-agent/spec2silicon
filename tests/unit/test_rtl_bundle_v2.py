"""新工程契约定义；只验证身份与控制流，不把 mock 作为 EDA PASS。"""
from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from app.errors import ArtifactIntegrityError, ConfigurationError
from app.models.rtl_bundle import (
    MAX_BUNDLE_BYTES,
    MAX_SOURCE_BYTES,
    BundleTextInput,
    RTLBundle,
    SourceText,
)
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.rtl_bundle import (
    copy_bundle,
    materialize_bundle,
    read_bundle,
    store_bundle,
    store_registered_bundle,
    validate_includes,
)


def source(**changes: object) -> BundleTextInput:
    payload = {
        "top": "fifo", "entry_file": "rtl/fifo.sv", "include_dirs": [".", "include"],
        "parameters": {"DATA_WIDTH": 8, "DEPTH": 16},
        "files": [
            {"path": "rtl/fifo.sv", "text": '`include "defs.svh"\nmodule fifo; endmodule\n'},
            {"path": "include/defs.svh", "role": "header", "text": "`define WIDTH 8\n"},
        ],
    }
    return BundleTextInput.model_validate({**payload, **changes})


@pytest.mark.parametrize("path", [
    "/a.sv", "../a.sv", "rtl/../a.sv", "C:/a.sv", "rtl\\a.sv", "a b.sv",
    "a$(x).sv", "-a.sv", "a;.sv", "CON.sv", "rtl/NUL.svh", "a//b.sv", "a./b.sv",
])
def test_unsafe_logical_paths_rejected(path: str) -> None:
    with pytest.raises(ValidationError):
        SourceText(path=path, text="module top; endmodule")


@pytest.mark.parametrize("files", [
    [{"path": "a.sv", "text": "a"}, {"path": "A.sv", "text": "a"}],
    [{"path": "rtl/a.sv", "text": "a"}, {"path": "RTL/b.sv", "text": "a"}],
    [{"path": "a.sv", "text": "a"}, {"path": "a.sv/b.sv", "text": "a"}],
])
def test_case_and_directory_collisions_rejected(files: list[dict]) -> None:
    with pytest.raises(ValidationError):
        BundleTextInput(top="fifo", entry_file=files[0]["path"], files=files)


def test_limits_use_utf8_bytes_and_keep_exact_boundaries() -> None:
    exact = SourceText(path="a.sv", text="x" * MAX_SOURCE_BYTES)
    with pytest.raises(ValidationError):
        SourceText(path="a.sv", text="汉" * (MAX_SOURCE_BYTES // 3 + 1))
    files = [exact.model_copy(update={"path": f"s{i}.sv"}) for i in range(8)]
    assert sum(len(item.text.encode("utf-8")) for item in files) == MAX_BUNDLE_BYTES
    BundleTextInput(top="fifo", entry_file="s0.sv", files=files)
    with pytest.raises(ValidationError):
        BundleTextInput(top="fifo", entry_file="s0.sv", files=[*files, SourceText(path="extra.sv", text="x")])
    with pytest.raises(ValidationError):
        BundleTextInput(
            top="fifo", entry_file="s0.sv",
            files=[SourceText(path=f"s{i}.sv", text="x") for i in range(33)])


@pytest.mark.parametrize("text,headers,includes", [
    ('`include FILE', {}, (".",)),
    ('`include "../private.svh"', {}, (".",)),
    ('`include "missing.svh"', {}, (".",)),
    ('`include "same.svh"', {"rtl/same.svh": "x", "inc/same.svh": "x"}, ("inc",)),
    ('`include "loop.svh"', {"rtl/loop.svh": '`include "fifo.sv"'}, (".",)),
])
def test_dynamic_missing_ambiguous_and_cyclic_includes_fail_closed(
    text: str, headers: dict[str, str], includes: tuple[str, ...]
) -> None:
    with pytest.raises(ConfigurationError):
        validate_includes({"rtl/fifo.sv": text, **headers}, includes)


def test_nested_include_and_string_comment_handling() -> None:
    graph = validate_includes({
        "rtl/fifo.sv": '// `include MISSING\nmodule fifo; `include "defs.svh"\nendmodule',
        "rtl/defs.svh": '`include "nested.svh"', "rtl/nested.svh": "`define X 1",
    }, (".",))
    assert graph["rtl/fifo.sv"] == ("rtl/defs.svh",)
    assert graph["rtl/defs.svh"] == ("rtl/nested.svh",)
    assert validate_includes({"a.sv": 'string s = "`include MISSING";'}, (".",)) == {"a.sv": ()}


def test_bundle_roundtrip_copy_and_preserved_tree(tmp_path: Path) -> None:
    store = ArtifactStore(tmp_path / "artifacts")
    bundle = store_bundle(store, "bundle-test-01", source())
    assert RTLBundle.model_validate_json(bundle.model_dump_json()) == bundle
    copied = copy_bundle(store, "bundle-test-02", bundle)
    assert copied.digest == bundle.digest
    assert copied.entry.run_id != bundle.entry.run_id
    staged = materialize_bundle(store, tmp_path / "staged", bundle)
    assert staged.entry.relative_to(staged.root).as_posix() == "rtl/fifo.sv"
    assert staged.headers[0].read_text() == read_bundle(store, bundle)["include/defs.svh"]
    assert materialize_bundle(store, tmp_path / "staged", bundle) == staged
    staged.entry.write_text("different", encoding="utf-8")
    with pytest.raises(ArtifactIntegrityError):
        materialize_bundle(store, tmp_path / "staged", bundle)


def test_header_order_path_include_and_parameter_changes_change_identity(tmp_path: Path) -> None:
    store = ArtifactStore(tmp_path / "artifacts")
    original = source()
    base = store_bundle(store, "bundle-test-03", original)
    payload = original.model_dump(mode="json")
    variations = [
        {**payload, "files": list(reversed(payload["files"]))},
        {**payload, "include_dirs": ["include", "."]},
        {**payload, "parameters": {"DATA_WIDTH": 8, "DEPTH": 32}},
        {**payload, "files": [payload["files"][0], {**payload["files"][1], "text": "`define WIDTH 16\n"}]},
        {
            **payload, "entry_file": "rtl/top.sv",
            "files": [{**payload["files"][0], "path": "rtl/top.sv"}, payload["files"][1]],
        },
    ]
    for payload in variations:
        altered = store_bundle(store, "bundle-test-03", BundleTextInput.model_validate(payload))
        assert altered.digest != base.digest
    assert read_bundle(store, base)["include/defs.svh"] == "`define WIDTH 8\n"


def test_symlinked_staging_is_rejected(tmp_path: Path) -> None:
    store = ArtifactStore(tmp_path / "artifacts")
    bundle = store_bundle(store, "bundle-test-04", source())
    destination = tmp_path / "real"
    destination.mkdir()
    link = tmp_path / "link"
    try:
        link.symlink_to(destination, target_is_directory=True)
    except OSError:
        pytest.skip("当前平台未授予符号链接权限")
    with pytest.raises(ConfigurationError):
        materialize_bundle(store, link, bundle)


def test_registered_golden_bundle_preserves_explicit_source_order_and_parameters(tmp_path: Path) -> None:
    directory = tmp_path / "examples/fifo/verification_packages/enhanced_v1/rtl"
    directory.mkdir(parents=True)
    (directory / "fifo.sv").write_text("module fifo; endmodule\n", encoding="utf-8")
    (directory / "support.sv").write_text("package support; endpackage\n", encoding="utf-8")
    root = "examples/fifo/verification_packages/enhanced_v1/rtl"
    store = ArtifactStore(tmp_path / "artifacts")
    bundle = store_registered_bundle(store, "golden-contract", root=tmp_path,
        top="fifo", entry=f"{root}/fifo.sv", sources=(f"{root}/support.sv", f"{root}/fifo.sv"),
        parameters={"DATA_WIDTH": 8, "DEPTH": 16})
    assert tuple(item.path for item in bundle.files if item.role == "source") == ("support.sv", "fifo.sv")
    assert bundle.entry_file == "fifo.sv" and bundle.parameters == {"DATA_WIDTH": 8, "DEPTH": 16}
    assert bundle.include_dirs == (".",)
    with pytest.raises(ConfigurationError):
        store_registered_bundle(store, "golden-contract", root=tmp_path, top="fifo",
            entry=f"{root}/fifo.sv", sources=(f"{root}/support.sv",), parameters={})
