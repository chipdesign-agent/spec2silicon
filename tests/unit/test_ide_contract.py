"""IDE v1 契约基础：与旧错误码隔离、双 CAS、输入固定和签名游标。"""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.api.v3.ide_contract import (
    IDE_MEDIA_TYPE,
    CursorBinding,
    CursorCodec,
    CursorPosition,
    DraftPrecondition,
    Page,
    PageQuery,
    RevisionCommitRequest,
    VerificationInputRequest,
    ide_response_headers,
    operation_identity,
    require_if_match,
    resource_etag,
    uses_ide_contract,
)
from app.errors import (
    ConfigurationError,
    ConflictError,
    InvalidRequestError,
    NotAcceptableError,
    PreconditionFailedError,
    PreconditionRequiredError,
)

DIGEST = "sha256:" + "a" * 64
BINDING = CursorBinding(scope_key="org/chip/ws", subject="user:owner", resource="designs", sort="created_at,id:desc")
POSITION = CursorPosition(id="a" * 32, created_at=datetime(2026, 1, 1, tzinfo=UTC))


@pytest.mark.parametrize("accept", [None, "*/*", "application/json", "text/html, application/json;q=0.9"])
def test_legacy_accept_does_not_opt_in(accept: str | None) -> None:
    assert not uses_ide_contract(accept)
    assert ConflictError.http_status == 409


@pytest.mark.parametrize("accept", [IDE_MEDIA_TYPE, IDE_MEDIA_TYPE.upper(), f"application/json,{IDE_MEDIA_TYPE};q=0.2"])
def test_explicit_media_type_negotiates_new_contract(accept: str) -> None:
    assert uses_ide_contract(accept)


@pytest.mark.parametrize("accept", [
    "application/vnd.chipdesign.ide.v2+json", f"{IDE_MEDIA_TYPE};q=0", f"{IDE_MEDIA_TYPE};q=nan",
    f"{IDE_MEDIA_TYPE};q=2", f"{IDE_MEDIA_TYPE};q=-1",
])
def test_unsupported_media_type_cannot_silently_fall_back(accept: str) -> None:
    with pytest.raises(NotAcceptableError) as caught:
        uses_ide_contract(accept)
    assert caught.value.http_status == 406


def test_headers_preserve_existing_vary_and_never_cache() -> None:
    headers = ide_response_headers(vary="Origin", etag='"sample"')
    assert headers == {
        "Content-Type": IDE_MEDIA_TYPE, "Cache-Control": "no-store", "Vary": "Origin, Accept", "ETag": '"sample"',
    }
    assert ide_response_headers(vary="accept")["Vary"] == "accept"
    assert ide_response_headers(vary="*")["Vary"] == "*"


def test_strong_etag_binds_resource_version_and_content() -> None:
    condition = DraftPrecondition(version=2, checksum=DIGEST)
    etag = resource_etag(resource="design/a/source", precondition=condition)
    require_if_match(etag, current_etag=etag)
    assert etag != resource_etag(resource="design/a/structure", precondition=condition)
    assert etag != resource_etag(resource="design/a/source", precondition=DraftPrecondition(version=3, checksum=DIGEST))
    with pytest.raises(PreconditionRequiredError) as missing:
        require_if_match(None, current_etag=etag)
    assert missing.value.http_status == 428
    with pytest.raises(PreconditionFailedError) as stale:
        require_if_match('"ide-v1-' + "0" * 64 + '"', current_etag=etag)
    assert stale.value.http_status == 412


@pytest.mark.parametrize("header", ["*", "0", 'W/"ide-v1-' + "0" * 64 + '"', '"a", "b"', ""])
def test_precondition_wildcards_weak_tags_and_lists_rejected(header: str) -> None:
    with pytest.raises(InvalidRequestError):
        require_if_match(header, current_etag='"ide-v1-' + "0" * 64 + '"')


def test_commit_requires_independent_source_and_structure_conditions() -> None:
    condition = {"version": 0, "checksum": DIGEST}
    assert RevisionCommitRequest(source=condition, structure=condition).structure.version == 0
    with pytest.raises(ValidationError):
        RevisionCommitRequest(source=condition)
    with pytest.raises(ValidationError):
        DraftPrecondition(version=True, checksum=DIGEST)


def test_run_submission_cannot_omit_plan_or_add_approved_resources() -> None:
    body = dict(task_id="a" * 32, plan_version_id="b" * 32, design_revision_id="c" * 32, input_checksum=DIGEST)
    assert VerificationInputRequest(**body).accept_clamp is False
    for field in body:
        with pytest.raises(ValidationError):
            VerificationInputRequest(**{key: value for key, value in body.items() if key != field})
    with pytest.raises(ValidationError):
        VerificationInputRequest(**body, approved_resources={"cpus": 100})


def test_operation_idempotency_separates_key_from_content_and_actor() -> None:
    args = dict(scope_key="a/b/c", subject="user:owner", operation="design/one/commit", key="save:17")
    first = operation_identity(**args, request={"source": 1, "structure": 2})
    replay = operation_identity(**args, request={"structure": 2, "source": 1})
    changed = operation_identity(**args, request={"source": 2, "structure": 2})
    assert first == replay
    assert first.key_digest == changed.key_digest and first.request_digest != changed.request_digest
    next_commit = operation_identity(**{**args, "key": "save:18"}, request={"source": 1, "structure": 2})
    assert next_commit.key_digest != first.key_digest
    for field in ("scope_key", "subject", "operation"):
        assert operation_identity(**{**args, field: "other"}, request={}).key_digest != first.key_digest
    for key in (None, "", "x" * 129, "with space", "a\nb"):
        with pytest.raises(InvalidRequestError):
            operation_identity(**{**args, "key": key}, request={})


def test_page_limits_and_empty_page_semantics() -> None:
    assert PageQuery().limit == 50
    assert PageQuery(limit=200).limit == 200
    for value in (0, 201, True, "50"):
        with pytest.raises(ValidationError):
            PageQuery(limit=value)
    page = Page[str](items=("one",), has_more=False)
    assert page.count is None and page.next_cursor is None
    for values in (
        dict(items=(), has_more=True, next_cursor="next"), dict(items=("one",), has_more=True),
        dict(items=(), has_more=False, next_cursor="next"), dict(items=("one",), has_more=False, count=0),
    ):
        with pytest.raises(ValidationError):
            Page[str](**values)


def test_signed_cursor_round_trips_time_and_version() -> None:
    codec = CursorCodec(b"unit-test-key-not-a-secret-32bytes")
    for position in (POSITION, CursorPosition(id="rev:1", version=3)):
        cursor = codec.encode(position, binding=BINDING)
        assert codec.decode(cursor, binding=BINDING) == position
        assert len(cursor) < 4096


@pytest.mark.parametrize("field,value", [
    ("scope_key", "org/other/ws"), ("subject", "user:other"), ("resource", "runs"),
    ("sort", "created_at,id:asc"), ("filters", {"state": "FAILED"}),
])
def test_cursor_cannot_cross_scope_actor_resource_filter_or_sort(field: str, value: object) -> None:
    codec = CursorCodec(b"unit-test-key-not-a-secret-32bytes")
    cursor = codec.encode(POSITION, binding=BINDING)
    with pytest.raises(InvalidRequestError):
        codec.decode(cursor, binding=CursorBinding.model_validate({**BINDING.model_dump(), field: value}))


def test_invalid_cursor_and_key_fail_without_echoing_secrets() -> None:
    codec = CursorCodec(b"unit-test-key-not-a-secret-32bytes")
    cursor = codec.encode(POSITION, binding=BINDING)
    for invalid in (".", "", "a.b.c", "x" * 4097, cursor + "=", cursor[:-5] + "other"):
        with pytest.raises(InvalidRequestError) as caught:
            codec.decode(invalid, binding=BINDING)
        assert caught.value.to_dict() == {"code": "INVALID_REQUEST", "message": "分页游标无效，请重新查询"}
    with pytest.raises(InvalidRequestError):
        CursorCodec(b"other-test-key-not-a-secret-32bytes").decode(cursor, binding=BINDING)
    with pytest.raises(ConfigurationError):
        CursorCodec(b"short")
    assert "unit-test-key" not in repr(codec)


@pytest.mark.parametrize("body", [
    {"id": "x"}, {"id": "x", "created_at": "2026-01-01T00:00:00"},
    {"id": "x", "version": 2, "created_at": "2026-01-01T00:00:00Z"},
    {"id": "x", "version": 2, "offset": 100},
])
def test_cursor_position_rejects_ambiguous_or_offset_coordinates(body: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        CursorPosition.model_validate_json(json.dumps(body))
