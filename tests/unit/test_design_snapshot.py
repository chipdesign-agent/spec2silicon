"""P0-A：设计快照身份与两级配置哈希（纯单元测试，不触库、不落盘）。"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from app.models.artifacts import ArtifactRef, normalize_checksum
from app.models.design_snapshot import (
    MAX_DECLARED_PORTS,
    MAX_PARAMETER_RANGE,
    DesignSnapshotIdentity,
    RunConfigOverrides,
    SimulationOverrides,
    ToolchainProfile,
    artifact_identity,
    text_digest,
)
from app.models.enums import ArtifactKind, Phase
from app.models.rtl_bundle import MAX_BUNDLE_BYTES, MAX_SOURCE_BYTES, text_bundle_digest

ENTRY_TEXT = "module fifo; endmodule\n"
PKG_TEXT = "package fifo_pkg;\nendpackage\n"


def file_entry(path: str, text: str, role: str = "source") -> dict[str, object]:
    return {
        "path": path,
        "role": role,
        "size_bytes": len(text.encode("utf-8")),
        "file_digest": text_digest(text),
    }


def snapshot(**changes: object) -> DesignSnapshotIdentity:
    payload: dict[str, object] = {
        "design_id": "3f6c9e0b8a1d4a2c9f7e5b3a1c0d2e4f",
        "design_key": "fifo",
        "top_module": "fifo",
        "entry_file": "rtl/fifo.sv",
        "include_dirs": [".", "rtl"],
        "parameters": {"DATA_WIDTH": 8, "DEPTH": 16},
        "declared_ports": [
            {"name": "clk", "direction": "input", "width": 1},
            {"name": "dout", "direction": "output", "width": 8},
        ],
        "files": [
            file_entry("rtl/fifo.sv", ENTRY_TEXT),
            file_entry("rtl/fifo_pkg.sv", PKG_TEXT),
        ],
        "compile_order": ["rtl/fifo.sv", "rtl/fifo_pkg.sv"],
        "constraints": [
            {"name": "fifo_assertions", "kind": "sva", "digest": text_digest("assert property (1);")},
        ],
        "design_configuration": {
            "verification_package": "legacy",
            "synthesis": {"target": "generic", "clock_period_ns": 10},
            "formal": {"mode": "prove", "depth": 40, "tasks": ["fifo_assertions"]},
        },
    }
    return DesignSnapshotIdentity.model_validate({**payload, **changes})


def test_identity_is_deterministic_and_has_five_hashes() -> None:
    first, second = snapshot(), snapshot()
    assert first.snapshot_hash == second.snapshot_hash
    assert first.files_digest == second.files_digest
    assert first.design_config_hash == second.design_config_hash
    assert first.snapshot_hash.startswith("sha256:") and len(first.snapshot_hash) == 71
    assert first.run_config_hash() == second.run_config_hash()


def test_identity_payload_round_trips() -> None:
    original = snapshot()
    rebuilt = DesignSnapshotIdentity.model_validate(original.identity_payload())
    assert rebuilt.snapshot_hash == original.snapshot_hash


def test_one_byte_change_flows_into_snapshot_hash() -> None:
    baseline = snapshot()
    tampered = snapshot(
        files=[
            file_entry("rtl/fifo.sv", "module fifo; endmodule"),
            file_entry("rtl/fifo_pkg.sv", PKG_TEXT),
        ]
    )
    assert tampered.files[0].file_digest != baseline.files[0].file_digest
    assert tampered.files_digest != baseline.files_digest
    assert tampered.snapshot_hash != baseline.snapshot_hash


def test_files_order_is_normalized_but_compile_order_is_not() -> None:
    baseline = snapshot()
    reordered = snapshot(files=list(reversed(baseline.files)))
    assert reordered.files_digest == baseline.files_digest
    assert reordered.snapshot_hash == baseline.snapshot_hash

    swapped = snapshot(compile_order=["rtl/fifo_pkg.sv", "rtl/fifo.sv"])
    assert swapped.files_digest == baseline.files_digest
    assert swapped.snapshot_hash != baseline.snapshot_hash


def test_run_overrides_only_change_run_config_hash() -> None:
    baseline = snapshot()
    noisy = RunConfigOverrides(
        simulation=SimulationOverrides(seed=7, timeout_s=600, waves=True, coverage=True),
        enabled_eda_stages=("formal", "sim"),
        execution_target="default@verilator",
        resource_profile="large",
        llm_mode="replay",
        toolchain=ToolchainProfile(declared_versions={"verilator": "5.x"}),
    )
    assert noisy.payload()["enabled_eda_stages"] == ["formal", "sim"]
    assert baseline.run_config_hash() != baseline.run_config_hash(noisy)
    # 设计级哈希完全不受影响：这是"同 revision 换跑法"的判据。
    assert baseline.snapshot_hash == snapshot().snapshot_hash
    assert baseline.design_config_hash == snapshot().design_config_hash


def test_design_configuration_change_creates_new_identity() -> None:
    baseline = snapshot()
    deeper = snapshot(
        design_configuration={
            "verification_package": "legacy",
            "synthesis": {"target": "generic", "clock_period_ns": 10},
            "formal": {"mode": "prove", "depth": 64, "tasks": ["fifo_assertions"]},
        }
    )
    assert deeper.files_digest == baseline.files_digest
    assert deeper.design_config_hash != baseline.design_config_hash
    assert deeper.snapshot_hash != baseline.snapshot_hash


def test_verification_package_is_design_level_not_run_level() -> None:
    enhanced = snapshot(
        design_configuration={
            "verification_package": "enhanced-v1",
            "synthesis": {"target": "generic", "clock_period_ns": 10},
            "formal": {"mode": "prove", "depth": 40, "tasks": ["fifo_assertions"]},
        }
    )
    assert enhanced.snapshot_hash != snapshot().snapshot_hash
    assert "verification_package" not in RunConfigOverrides().payload()


def test_parameters_change_all_config_hashes() -> None:
    baseline = snapshot()
    wider = snapshot(parameters={"DATA_WIDTH": 16, "DEPTH": 16})
    assert wider.snapshot_hash != baseline.snapshot_hash
    assert wider.design_config_hash != baseline.design_config_hash
    assert wider.run_config_hash() != baseline.run_config_hash()


def artifact(created_at: datetime, phase: Phase | None, duplicate_of: int | None) -> ArtifactRef:
    return ArtifactRef(
        run_id="design-3f6c9e0b8a1d4a2c9f7e5b3a1c0d2e4f",
        name="file_7d0c9a1b2c3d4e5f6a7b8c9d",
        version=2,
        filename="fifo.sv",
        checksum=text_digest(ENTRY_TEXT),
        size_bytes=len(ENTRY_TEXT.encode("utf-8")),
        media_type="text/x-systemverilog",
        kind=ArtifactKind.RTL,
        phase=phase,
        created_at=created_at,
        duplicate_of=duplicate_of,
    )


def test_artifact_projection_ignores_audit_fields() -> None:
    now = datetime(2026, 1, 1, tzinfo=UTC)
    plain = artifact(now, None, None)
    audited = artifact(now + timedelta(days=3), Phase.PHASE_2, 1)
    assert plain.model_dump() != audited.model_dump()
    assert artifact_identity(plain) == artifact_identity(audited)
    assert set(artifact_identity(plain)) == {
        "run_id", "name", "version", "filename", "checksum", "size_bytes", "media_type", "kind",
    }
    assert artifact_identity(plain)["kind"] == ArtifactKind.RTL.value
    assert text_bundle_digest({"file": artifact_identity(plain)}) == text_bundle_digest(
        {"file": artifact_identity(audited)}
    )


def test_text_digest_matches_artifact_store_checksum() -> None:
    import hashlib

    assert text_digest(ENTRY_TEXT) == "sha256:" + hashlib.sha256(ENTRY_TEXT.encode("utf-8")).hexdigest()
    assert normalize_checksum(text_digest(ENTRY_TEXT)[len("sha256:"):]) == text_digest(ENTRY_TEXT)


def test_manifest_payload_is_identity_plus_metadata() -> None:
    identity = snapshot()
    manifest = identity.manifest_payload()
    assert manifest["snapshot_hash"] == identity.snapshot_hash
    assert manifest["files_digest"] == identity.files_digest
    assert manifest["design_config_hash"] == identity.design_config_hash
    assert manifest["limits"]["max_total_bytes"] == MAX_BUNDLE_BYTES
    assert DesignSnapshotIdentity.model_validate(
        {key: manifest[key] for key in identity.identity_payload()}
    ).snapshot_hash == identity.snapshot_hash


def test_declared_ports_may_be_unknown() -> None:
    assert snapshot(declared_ports=None).declared_ports is None
    with pytest.raises(ValidationError):
        snapshot(declared_ports=[])


def test_registry_design_key_is_accepted() -> None:
    registry = snapshot(design_key="registry:fifo", design_id="0" * 32)
    assert registry.snapshot_hash.startswith("sha256:")


@pytest.mark.parametrize("path", [
    "/abs/a.sv", "../a.sv", "rtl/../a.sv", "C:/a.sv", "rtl\\a.sv", "CON.sv", "-a.sv",
])
def test_unsafe_paths_are_rejected(path: str) -> None:
    with pytest.raises(ValidationError):
        snapshot(files=[file_entry(path, ENTRY_TEXT)], compile_order=[path], entry_file=path)


@pytest.mark.parametrize("files", [
    [file_entry("rtl/a.sv", ENTRY_TEXT), file_entry("rtl/A.sv", ENTRY_TEXT)],
    [file_entry("rtl/a.sv", ENTRY_TEXT), file_entry("rtl/a.sv", ENTRY_TEXT)],
    [file_entry("rtl/a.sv", ENTRY_TEXT), file_entry("rtl/a.sv/b.sv", ENTRY_TEXT)],
])
def test_layout_collisions_are_rejected(files: list[dict[str, object]]) -> None:
    with pytest.raises(ValidationError):
        snapshot(files=files, entry_file=files[0]["path"], compile_order=[str(item["path"]) for item in files])


def test_headers_must_not_appear_in_compile_order() -> None:
    header = file_entry("rtl/fifo_defs.svh", "`define W 8\n", role="header")
    ok = snapshot(files=[file_entry("rtl/fifo.sv", ENTRY_TEXT), header],
                  compile_order=["rtl/fifo.sv"], include_dirs=[".", "rtl"])
    assert ok.files_digest.startswith("sha256:")
    with pytest.raises(ValidationError):
        snapshot(files=[file_entry("rtl/fifo.sv", ENTRY_TEXT), header],
                 compile_order=["rtl/fifo.sv", "rtl/fifo_defs.svh"], include_dirs=[".", "rtl"])


def test_compile_order_must_exactly_cover_sources() -> None:
    with pytest.raises(ValidationError):
        snapshot(compile_order=["rtl/fifo.sv"])
    with pytest.raises(ValidationError):
        snapshot(compile_order=["rtl/fifo.sv", "rtl/fifo_pkg.sv", "rtl/fifo.sv"])
    with pytest.raises(ValidationError):
        snapshot(compile_order=[])


def test_entry_file_must_be_a_source() -> None:
    with pytest.raises(ValidationError):
        snapshot(entry_file="rtl/missing.sv")


def test_limits_and_contract_fields_are_enforced() -> None:
    too_many = [file_entry(f"rtl/m{index}.sv", ENTRY_TEXT) for index in range(33)]
    with pytest.raises(ValidationError):
        snapshot(files=too_many, compile_order=[str(item["path"]) for item in too_many])

    oversized = [{"path": "rtl/huge.sv", "role": "source",
                  "size_bytes": MAX_SOURCE_BYTES + 1, "file_digest": text_digest("x")}]
    with pytest.raises(ValidationError):
        snapshot(files=oversized, compile_order=["rtl/huge.sv"], entry_file="rtl/huge.sv")

    total = [{"path": f"rtl/b{index}.sv", "role": "source",
              "size_bytes": MAX_SOURCE_BYTES, "file_digest": text_digest("x")} for index in range(9)]
    with pytest.raises(ValidationError):
        snapshot(files=total, compile_order=[str(item["path"]) for item in total], entry_file="rtl/b0.sv")


@pytest.mark.parametrize("changes", [
    {"top_module": "1fifo"},
    {"parameters": {"DATA-WIDTH": 8}},
    {"parameters": {"DEPTH": MAX_PARAMETER_RANGE}},
    {"constraints": [
        {"name": "dup", "kind": "sva", "digest": text_digest("a")},
        {"name": "dup", "kind": "sdc", "digest": text_digest("b")},
    ]},
    {"declared_ports": [
        {"name": "clk", "direction": "input", "width": 1},
        {"name": "clk", "direction": "output", "width": 1},
    ]},
    {"design_configuration": {
        "verification_package": "legacy",
        "formal": {"mode": "prove", "depth": 40, "tasks": ["missing_task"]},
    }},
])
def test_contract_violations_are_rejected(changes: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        snapshot(**changes)


def test_declared_ports_bound_is_enforced() -> None:
    ports = [{"name": f"p{index}", "direction": "input", "width": 1} for index in range(MAX_DECLARED_PORTS + 1)]
    with pytest.raises(ValidationError):
        snapshot(declared_ports=ports)


def test_extra_fields_are_forbidden() -> None:
    with pytest.raises(ValidationError):
        snapshot(toolchain={"execution_target": "default@verilator"})
