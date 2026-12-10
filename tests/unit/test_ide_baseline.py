"""完整 IDE 的范围与兼容性基线；这些测试通过不代表产品验收通过。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import FastAPI

from app.api.v3.designs import register_design_routes
from app.api.v3.ide_contract import IDE_MEDIA_TYPE
from app.api.v3.verification_tasks import register_verification_task_routes
from app.design.models import DesignDraftBody
from app.models.design_snapshot import DesignSnapshotIdentity, text_digest
from app.models.rtl_bundle import text_bundle_digest
from app.persistence.unified_schema import UNIFIED_MIGRATIONS

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures"


def acceptance_config() -> dict[str, Any]:
    return json.loads((ROOT / "config" / "ide_acceptance.json").read_text(encoding="utf-8"))


def legacy_openapi_projection() -> dict[str, dict[str, str]]:
    # 仅注册真实 Controller 并生成 OpenAPI，不执行替身业务/EDA，也不连接数据库。
    app = FastAPI()
    register_design_routes(app, store=object(), service=object())
    register_verification_task_routes(app, service=object(), runs=object())
    schema = app.openapi()
    return {
        "schemas": {name: text_bundle_digest(body) for name, body in schema["components"]["schemas"].items()},
        "paths": {path: text_bundle_digest(body) for path, body in schema["paths"].items()},
    }


def test_all_requirements_remain_mandatory_and_page_map_is_complete() -> None:
    config = acceptance_config()
    assert config["schema_version"] == 1 and config["contract_media_type"] == IDE_MEDIA_TYPE
    assert config["policy"] == {
        "all_requirements_mandatory": True, "test_fixtures_are_not_execution_evidence": True,
        "missing_environment_is_blocked": True, "legacy_hashes_immutable": True, "browser_calls_eda": False,
    }
    requirements = config["requirements"]
    assert [row["id"] for row in requirements] == [f"IDE-{number:03d}" for number in range(1, 24)]
    assert set(requirements[1]["routes"]) == {"overview", "canvas", "revisions", "tasks", "runs", "reports", "files"}
    assert requirements[2]["area"] == "RTL Structure Canvas"
    assert requirements[7]["area"] == "Verification Workflow Canvas"
    for row in requirements:
        assert row["sources"] and row["api"] and row["routes"] and row["acceptance"]
        assert row["phase"] in {f"P{index}" for index in range(1, 8)}
        assert row["state"] in {"pending", "in_progress", "passed", "failed", "blocked"}
        if row["state"] == "passed":
            assert row.get("automated_evidence") and row.get("integration_evidence"), row["id"]
    assert config["final_acceptance"] in {"pending", "passed", "failed", "blocked"}
    if config["final_acceptance"] == "passed":
        assert all(row["state"] == "passed" for row in requirements)
        assert config.get("final_acceptance_report")


def test_historical_migration_checksum_and_order_are_frozen() -> None:
    protected = acceptance_config()["protected_migrations"]
    assert len(protected) == 11
    assert [migration.name for migration in UNIFIED_MIGRATIONS[:11]] == list(protected)
    for migration in UNIFIED_MIGRATIONS[:11]:
        assert migration.checksum == protected[migration.name], migration.name


def test_existing_canvas_tests_are_not_deleted_and_migration_behaviors_have_destinations() -> None:
    config = acceptance_config()
    paths = config["canvas_regression_files"]
    assert len(paths) == len(set(paths)) == 20
    for path in paths:
        assert (ROOT / path).is_file(), path
        assert (ROOT / path).stat().st_size > 0, path
    assert len(config["historical_capability_migrations"]) == 3
    for item in config["historical_capability_migrations"]:
        assert item["behavior"] and item["target"] and item["phase"]
        if item["state"] == "passed":
            assert item.get("tests") and item.get("integration_evidence")
    assert set(config["baseline_tests"]) == {row["id"] for row in config["requirements"]}
    for tests in config["baseline_tests"].values():
        assert tests
        for path in tests:
            assert (ROOT / path).is_file(), path


def test_legacy_identity_fixed_hashes_bytes_and_compile_order() -> None:
    fixture = json.loads((FIXTURES / "ide_legacy_identity_v1.json").read_text(encoding="utf-8"))
    identity = DesignSnapshotIdentity.model_validate(fixture["identity"])
    for name in ("snapshot_hash", "files_digest", "design_config_hash"):
        assert getattr(identity, name) == fixture[name]
    assert identity.run_config_hash() == fixture["run_config_hash"]
    for file in identity.files:
        text = fixture["source_texts"][file.path]
        assert text_digest(text) == file.file_digest
        assert len(text.encode("utf-8")) == file.size_bytes
    restored = DesignDraftBody.from_manifest(
        identity.manifest_payload(), fixture["source_texts"], base_revision_id=None,
    )
    assert restored.compile_order == identity.compile_order
    assert restored.to_identity(design_key=identity.design_key).snapshot_hash == fixture["snapshot_hash"]
    assert {file.path: file.text for file in restored.files} == fixture["source_texts"]


def test_legacy_openapi_paths_and_dtos_remain_compatible() -> None:
    baseline = json.loads((FIXTURES / "ide_legacy_openapi.json").read_text(encoding="utf-8"))
    actual = legacy_openapi_projection()
    for section in ("schemas", "paths"):
        for name, digest in baseline[section].items():
            assert actual[section].get(name) == digest, f"旧契约变化需要显式兼容处理：{name}"
