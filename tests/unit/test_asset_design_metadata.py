"""资产 Design 新建与 metadata 契约；只测模型与批准模板复制，不执行 EDA。"""

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.design.asset_service import DraftAssetService
from app.design.models import (
    AssetDesignCreate,
    AssetDesignPatch,
    AssetDesignView,
    DesignMetadata,
)
from app.errors import InvalidRequestError
from app.models.design_snapshot import text_digest
from app.runtime.workspace import repository_root
from app.security.scope import ResourceScope
from app.storage.artifact_store import ArtifactStore
from app.verification.registry import get_design_profile


class _StubDatabase:
    """create 的非 DB 前置校验不会触碰存储；模板复制只经过对象层。"""

    def ensure_unified_schema(self) -> None:  # pragma: no cover - 约定桩
        pass

    def ensure_schema(self) -> None:  # pragma: no cover - 约定桩
        pass


def _view(**overrides) -> AssetDesignView:
    values: dict = {
        "design_id": "a" * 32, "design_key": "fifo", "display_name": "FIFO", "top_module": "fifo",
        "status": "active", "metadata": DesignMetadata(), "metadata_version": 0,
        "draft_authority": "assets", "head_revision_id": None, "head_seq": 0,
        "created_by": "user:x", "created_at": datetime(2026, 1, 1, tzinfo=UTC),
        "updated_at": datetime(2026, 1, 2, tzinfo=UTC),
    }
    values.update(overrides)
    return AssetDesignView(**values)


def test_metadata_checksum_is_stable_and_content_sensitive() -> None:
    assert DesignMetadata().checksum == DesignMetadata().checksum
    assert DesignMetadata(description="a").checksum != DesignMetadata(description="b").checksum
    assert DesignMetadata(tags=("perf",)).checksum != DesignMetadata(tags=("Perf",)).checksum
    assert DesignMetadata(template_source=None).checksum != DesignMetadata(template_source="x").checksum


@pytest.mark.parametrize("tags", [(" x",), ("x ",), ("x", "X"), ("",), ("t" * 65)])
def test_metadata_rejects_blank_duplicate_or_oversized_tags(tags: tuple[str, ...]) -> None:
    with pytest.raises(ValidationError):
        DesignMetadata(tags=tags)


def test_create_model_requires_mode_consistency() -> None:
    with pytest.raises(ValidationError):
        AssetDesignCreate(design_key="x")
    with pytest.raises(ValidationError):
        AssetDesignCreate(design_key="x", top_module="fifo", template="fifo")
    with pytest.raises(ValidationError):
        AssetDesignCreate(design_key="x", mode="template")
    with pytest.raises(ValidationError):
        AssetDesignCreate(design_key="x", mode="template", template="fifo", top_module="my_fifo")
    created = AssetDesignCreate(design_key="fifo-copy", mode="template", template="fifo",
                                description="d", tags=("golden",))
    assert created.metadata().template_source == "registry:fifo:legacy"
    assert created.metadata().description == "d"
    blank = AssetDesignCreate(design_key="x", top_module="top1")
    assert blank.metadata().template_source is None


def test_patch_requires_explicit_non_null_changes() -> None:
    with pytest.raises(ValidationError):
        AssetDesignPatch()
    with pytest.raises(ValidationError):
        AssetDesignPatch(description=None)
    with pytest.raises(ValidationError):
        AssetDesignPatch(display_name="   ")
    with pytest.raises(ValidationError):
        AssetDesignPatch(tags=("a", "A"))
    assert AssetDesignPatch(status="archived").model_dump(exclude_unset=True) == {"status": "archived"}
    patch = AssetDesignPatch.model_validate({"schema": 1, "description": "d", "tags": ["t1", "t2"]})
    assert patch.tags == ("t1", "t2") and patch.description == "d"


def test_view_checksum_covers_shared_design_fields() -> None:
    base = _view()
    assert base.checksum == _view().checksum
    changed = (
        base.model_copy(update={"display_name": "Other"}),
        base.model_copy(update={"status": "archived"}),
        base.model_copy(update={"head_seq": 1}),
        base.model_copy(update={"head_revision_id": "c" * 32}),
        base.model_copy(update={"metadata": DesignMetadata(description="d")}),
        base.model_copy(update={"metadata_version": 3}),
        base.model_copy(update={"draft_authority": "legacy"}),
    )
    for view in changed:
        assert view.checksum != base.checksum


def test_template_draft_replicates_approved_golden_bytes(tmp_path) -> None:
    service = DraftAssetService(_StubDatabase(), ArtifactStore(tmp_path))
    profile = get_design_profile("fifo", root=repository_root())
    draft = service._template_draft("b" * 32, profile)
    assert draft.top_module == "fifo" and draft.entry_file == "rtl/fifo.sv"
    assert draft.compile_order == ("rtl/fifo.sv",)
    assert draft.parameters == dict(profile.parameter_values)
    golden = (repository_root() / "examples/fifo/rtl/fifo.sv").read_bytes()
    assert service.documents.artifacts.read_bytes(draft.files[0].artifact) == golden
    assert draft.files[0].file_digest == text_digest(golden.decode("utf-8"))
    assert draft.legacy_toolchain is None and draft.base_revision_id is None
    prepared = service.documents.prepare(draft)
    assert service.documents.load(prepared) == draft


def test_create_rejects_non_workspace_scope_before_storage(tmp_path) -> None:
    service = DraftAssetService(_StubDatabase(), ArtifactStore(tmp_path))
    request = AssetDesignCreate(design_key="x", top_module="top1")
    with pytest.raises(InvalidRequestError):
        service.create(scope=ResourceScope.project_scope("t", "p"), request=request,
                       actor="user:a", now=datetime.now(UTC), idempotency_key="k-1")
