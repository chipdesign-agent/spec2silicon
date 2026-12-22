"""一次性 MySQL/MinIO + 真会话/授权：IDE 草稿、文件、Commit 与固定导出。"""

import hashlib
import io
import json
from contextlib import contextmanager
from datetime import UTC, datetime
from uuid import uuid4
from zipfile import ZipFile

import pytest
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.agent.llm import ScriptedLLM
from app.api.v3.app import create_v3_app
from app.api.v3.config import EnterpriseSettings
from app.api.v3.deps import EnterpriseContext, get_context
from app.api.v3.designs import register_design_routes
from app.api.v3.diffs import register_diff_routes
from app.api.v3.ide_contract import IDE_MEDIA_TYPE
from app.api.v3.ide_designs import register_ide_design_routes
from app.api.v3.ide_projects import register_ide_project_routes
from app.design.asset_revision_service import AssetRevisionService
from app.design.ledger import RevisionLedgerStore
from app.design.ledger_service import RevisionLedgerService
from app.design.models import APPROVED_TEMPLATES
from app.errors import ChipDesignError
from app.persistence.identity_store import MySQLDirectory, MySQLServiceTokenStore, MySQLSessionStore
from app.persistence.space_store import SpaceAdminStore
from app.runtime.workspace import repository_root
from app.security.auth_mode import AuthMode
from app.security.authorization import AuthorizationService, WorkspaceVisibility
from app.security.identity import PrincipalKind
from app.security.scope import ResourceScope, Role
from app.security.session import SessionService
from app.verification.registry import get_design_profile
from tests.integration.test_draft_assets_mysql import ACTOR, adopt
from tests.integration.test_draft_assets_mysql import create as create_assets
from tests.support.unified_mysql import isolated_unified_storage
from tests.unit.test_asset_generation import _structure
from tests.unit.test_asset_import import _zip
from tests.unit.test_diagram_rtl import RTL

pytestmark = pytest.mark.storage_docker

#: 测试用游标签名密钥；真密钥只来自 CDA_IDE_CURSOR_KEY，不落仓库。
CURSOR_KEY = b"ide-cursor-test-key-0123456789ab"


@pytest.fixture(scope="module")
def storage(tmp_path_factory):
    with isolated_unified_storage(tmp_path_factory.mktemp("ide-api"), ready_ledger=True) as opened:
        spaces = SpaceAdminStore(opened.database)
        spaces.create_tenant("assets", "IDE API test tenant")
        spaces.create_project("assets", "p", "IDE API test project")
        yield opened


def create(storage):
    scope, design, body, service = create_assets(storage)
    SpaceAdminStore(storage.database).create_workspace(
        scope.tenant, scope.project, scope.workspace, scope.owner, "IDE API test workspace",
    )
    return scope, design, body, service


@contextmanager
def client_for(storage, scope, *, subject=ACTOR, role=Role.DEVELOPER, full_app=False,
               generation_llm: ScriptedLLM | None = None, cursor_key: bytes | None = CURSOR_KEY):
    db = storage.database
    spaces = SpaceAdminStore(db)
    # PROJECT_ADMIN 只能绑在 project 级；workspace 级另给 DEVELOPER 保底。
    if role is Role.PROJECT_ADMIN:
        spaces.upsert_membership(subject, ResourceScope.project_scope(scope.tenant, scope.project), role)
        role = Role.DEVELOPER
    spaces.upsert_membership(subject, scope, role)
    directory = MySQLDirectory(db)
    authz = AuthorizationService(directory)
    sessions = SessionService(MySQLSessionStore(db))
    issued = sessions.issue(authz.principal(subject, kind=PrincipalKind.USER, issuer="local"))
    context = EnterpriseContext(settings=EnterpriseSettings(auth_mode=AuthMode.LOCAL_TOKEN), database=db,
                                directory=directory, spaces=spaces, sessions=sessions, authz=authz,
                                tokens=MySQLServiceTokenStore(db), artifacts=storage.artifacts,
                                legacy=None, oidc=None, local_tokens=None)
    app = FastAPI()
    ledger = RevisionLedgerStore(db)
    legacy = RevisionLedgerService(ledger, storage.artifacts)
    register_design_routes(app, store=ledger, service=legacy)
    register_diff_routes(app, database=db, artifacts=storage.artifacts, store=ledger, service=legacy)
    register_ide_design_routes(app, revisions=AssetRevisionService(db, storage.artifacts),
                               generation_llm=generation_llm, cursor_key=cursor_key)
    register_ide_project_routes(app, database=db)

    @app.exception_handler(ChipDesignError)
    async def on_error(request, exc):
        return JSONResponse(exc.public_dict(), status_code=exc.http_status)

    @app.exception_handler(RequestValidationError)
    async def on_validation(request, exc):
        return JSONResponse({"code": "INVALID_REQUEST"}, status_code=422)

    if full_app:
        # 此标识仅选择统一 Router 装配，不提交 EDA 作业，也不声称该测试镜像可执行。
        app = create_v3_app(
            settings=EnterpriseSettings(auth_mode=AuthMode.LOCAL_TOKEN,
                                        unified_scratch_image_id="sha256:" + "a" * 64,
                                        ide_cursor_key=cursor_key),
            database=db, artifacts=storage.artifacts, bind_host="127.0.0.1",
        )
    else:
        app.dependency_overrides[get_context] = lambda: context
    with TestClient(app) as client:
        client.cookies.set("cda_session", issued.token)
        client.headers.update({"Accept": IDE_MEDIA_TYPE, "X-CSRF-Token": issued.csrf_token})
        yield client, sessions, issued


def base(scope, design) -> str:
    return f"/api/v3/workspaces/{scope.tenant}/{scope.project}/{scope.workspace}/designs/{design.design_id}"


def test_region_advice_reads_only_saved_scope_without_model(storage) -> None:
    scope, design, _, drafts = create(storage)
    _, structure = adopt(drafts, scope, design)
    payload = {
        "scope_id": None, "block_ids": ["b2"], "net_ids": [], "base_revision_id": None,
        "question": "What drives this block?", "intent": "analyze", "structure_version": structure.version,
        "structure_checksum": structure.prepared.checksum,
    }
    url = base(scope, design) + "/region-advice"
    with client_for(storage, scope) as (client, _, _):
        response = checked(client.post(url, json=payload))
        assert response["model_state"] == "unavailable" and response["proposal"] is None
        assert {fact["id"] for fact in response["facts"]} == {"block:b2", "net:n1"}
        assert client.post(url, json={**payload, "scope_id": "b1"}).status_code == 422
        assert client.post(url, json={**payload, "structure_version": structure.version + 1}).status_code == 409
        assert client.post(url, json={**payload, "source": "untrusted client source"}).status_code == 422
        assert client.post(url, json=payload, headers={"X-CSRF-Token": "bad"}).status_code == 401


def test_legacy_canvas_upgrade_is_explicit_scoped_and_keeps_history(storage):
    scope, design, body, drafts = create(storage)
    other_scope, other, _, _ = create(storage)
    ledger = RevisionLedgerService(RevisionLedgerStore(storage.database), storage.artifacts)
    baseline = ledger.commit(scope=scope, design=design, body=body, expected_draft_version=0,
                             actor=ACTOR, now=datetime.now(UTC), message="冻结旧版本").revision
    url = base(scope, design)
    upgrade_url = url + "/structure/legacy-upgrade"
    before = drafts.legacy.draft(scope=scope, design_id=design.design_id)
    assert before is not None
    with client_for(storage, scope) as (client, _, _):
        preview = checked(client.get(upgrade_url))
        assert preview["legacy"] == {"version": before.version, "checksum": before.checksum}
        assert set(preview) == {"design_id", "legacy", "draft"}
        assert set(preview["draft"]["blocks"]) == {"b1", "b2"}
        assert checked(client.get(url))["draft_authority"] == "legacy"
        assert client.post(upgrade_url, json={"legacy": preview["legacy"], "confirmed": True}).status_code == 403
    with client_for(storage, scope, role=Role.PROJECT_ADMIN) as (client, _, _):
        assert client.post(upgrade_url, json={"legacy": preview["legacy"], "confirmed": False}).status_code == 422
        stale = {**preview["legacy"], "version": before.version + 1}
        assert client.post(upgrade_url, json={"legacy": stale, "confirmed": True}).status_code == 412
        assert checked(client.get(url))["draft_authority"] == "legacy"
        requested = {"legacy": preview["legacy"], "confirmed": True}
        assert checked(client.post(upgrade_url, json=requested))["replayed"] is False
        assert checked(client.post(upgrade_url, json=requested))["replayed"] is True
        assert client.post(upgrade_url, json={"legacy": stale, "confirmed": True}).status_code == 412
        assert checked(client.get(url))["head_revision_id"] == baseline.design_revision_id
        assert checked(client.get(url + "/structure/draft"))["draft"] == preview["draft"]
        source = checked(client.get(url + "/files/rtl/fifo.sv"))["text"]
        assert source == body.files[0].text
        assert checked(client.get(url + "/revisions/" + baseline.design_revision_id))["identity_schema"] == 1
    assert drafts.legacy.draft(scope=scope, design_id=design.design_id) == before
    assert drafts.view(scope=other_scope, design_id=other.design_id).draft_authority == "legacy"


def test_invalid_legacy_canvas_fails_closed(storage):
    scope, design, _, drafts = create(storage)
    current = drafts.legacy.draft(scope=scope, design_id=design.design_id)
    assert current is not None
    broken = current.body.model_copy(update={"diagram": {"schema": 99}})
    saved = drafts.legacy.put_draft(scope=scope, design_id=design.design_id, body=broken,
                                    expected_version=current.version, actor=ACTOR, now=datetime.now(UTC))
    with client_for(storage, scope, role=Role.PROJECT_ADMIN) as (client, _, _):
        url = base(scope, design)
        upgrade_url = url + "/structure/legacy-upgrade"
        assert client.get(upgrade_url).status_code == 422
        assert client.post(upgrade_url, json={"legacy": {"version": saved.version, "checksum": saved.checksum},
                                              "confirmed": True}).status_code == 422
        assert checked(client.get(url))["draft_authority"] == "legacy"
    assert drafts.legacy.draft(scope=scope, design_id=design.design_id) == saved


def designs_url(scope) -> str:
    return f"/api/v3/workspaces/{scope.tenant}/{scope.project}/{scope.workspace}/designs"


def templates_url(scope) -> str:
    return f"/api/v3/workspaces/{scope.tenant}/{scope.project}/{scope.workspace}/design-templates"


def create_empty(client, scope, index: int) -> dict:
    payload = {
        "schema": 1, "design_key": f"p2-list-{index}", "display_name": f"List {index}",
        "mode": "empty", "top_module": "fifo", "description": "列表分页夹具",
        "category": "rtl" if index % 2 == 0 else "ip", "tags": ["golden"] if index == 1 else [],
    }
    return checked(client.post(designs_url(scope), json=payload,
                               headers={"Idempotency-Key": f"p2-list-{index}"}), 201)


def checked(response, status=200):
    assert response.status_code == status, response.text
    assert response.headers["Vary"] == "Accept" and response.headers["Cache-Control"] == "no-store"
    return response.json()


def commit_payload(client, url):
    source = checked(client.get(url + "/draft"))
    structure = checked(client.get(url + "/structure/draft"))
    return {"schema": 1, "source": {"version": source["source_version"], "checksum": source["checksum"]},
            "structure": {"version": structure["structure_version"], "checksum": structure["checksum"]},
            "message": "HTTP 双草稿提交"}


def test_http_independent_drafts_file_cas_and_legacy_contract(storage):
    scope, design, body, service = create(storage)
    adopt(service, scope, design)
    url = base(scope, design)
    with client_for(storage, scope) as (client, _, _):
        old = checked(client.get(url + "/draft", headers={"Accept": "application/json"}))
        assert old["draft"]["schema"] == 3
        source_response = client.get(url + "/draft")
        source = checked(source_response)
        assert source["draft"]["schema"] == 4 and all("text" not in file for file in source["draft"]["files"])
        graph_response = client.get(url + "/structure/draft")
        graph = checked(graph_response)
        assert graph["draft"]["schema"] == "rtl-structure@1"
        assert source_response.headers["ETag"] != graph_response.headers["ETag"]
        checked(client.put(url + "/draft", json=source["draft"]), 428)
        checked(client.put(url + "/draft", json=source["draft"],
                           headers={"If-Match": graph_response.headers["ETag"]}), 412)
        source["draft"]["parameters"]["DEPTH"] = 32
        saved = checked(client.put(url + "/draft", json=source["draft"],
                                   headers={"If-Match": source_response.headers["ETag"]}))
        assert saved["source_version"] == 1
        assert checked(client.get(url + "/structure/draft")) == graph
        checked(client.put(url + "/draft", json=source["draft"],
                           headers={"If-Match": source_response.headers["ETag"]}), 412)
        checked(client.put(url + "/draft", json=body.payload(),
                           headers={"Accept": "application/json", "If-Match": str(old["version"])}), 409)
        file_response = client.get(url + "/files/rtl/fifo.sv")
        file = checked(file_response)
        assert file["text"] == body.files[0].text
        changed = file["text"] + "// 用户修改\r\n"
        new_source = checked(client.put(url + "/files/rtl/fifo.sv", json={"text": changed},
                                        headers={"If-Match": file_response.headers["ETag"]}))
        assert new_source["source_version"] == 2
        assert checked(client.get(url + "/files/rtl/fifo.sv"))["text"] == changed
        assert checked(client.get(url + "/structure/draft")) == graph
        checked(client.put(url + "/files/rtl/fifo.sv", json={"text": changed},
                           headers={"If-Match": file_response.headers["ETag"]}), 412)
        historical = checked(client.get(url + "/draft?version=0"))
        assert historical["source_version"] == 0 and historical["draft"]["parameters"]["DEPTH"] == 16


def test_commit_replay_fixed_export_and_read_only_revision_file(storage):
    scope, design, body, service = create(storage)
    adopt(service, scope, design)
    url = base(scope, design)
    with client_for(storage, scope) as (client, _, _):
        payload = commit_payload(client, url)
        checked(client.post(url + "/revisions", json=payload), 422)
        first = checked(client.post(url + "/revisions", json=payload, headers={"Idempotency-Key": "commit-1"}), 201)
        rid = first["revision"]["revision_id"]
        assert first["revision"]["identity_schema"] == 2
        assert first["revision"]["source"]["base_revision_id"] is None
        replay = checked(client.post(url + "/revisions", json=payload, headers={"Idempotency-Key": "commit-1"}))
        assert not replay["created"] and replay["revision"] == first["revision"]
        checked(client.post(url + "/revisions", json={**payload, "message": "different"},
                            headers={"Idempotency-Key": "commit-1"}), 409)
        second = checked(client.post(url + "/revisions", json=payload, headers={"Idempotency-Key": "commit-2"}), 201)
        assert second["revision"]["revision_id"] != rid
        assert second["revision"]["snapshot_hash"] == first["revision"]["snapshot_hash"]
        assert checked(client.get(url + "/revisions/" + rid)) == first["revision"]
        export_url = url + "/exports?revision_id=" + rid
        original = client.get(export_url)
        assert original.status_code == 200 and original.headers["Content-Type"] == "application/zip"
        assert client.get(export_url).content == original.content
        with ZipFile(io.BytesIO(original.content)) as archive:
            assert archive.read("files/rtl/fifo.sv") == body.files[0].text.encode("utf-8")
            metadata = json.loads(archive.read("design.json"))
            assert metadata["revision_id"] == rid and metadata["compile_order"] == list(body.compile_order)
            assert b'"artifact"' not in archive.read("design.json")
            manifest = json.loads(archive.read("checksums.json"))
            for path, expected in manifest["files"].items():
                data = archive.read(path)
                assert expected == {"size_bytes": len(data), "checksum": "sha256:" + hashlib.sha256(data).hexdigest()}
        response = client.get(url + "/files/rtl/fifo.sv?revision_id=" + rid)
        historical = checked(response)
        assert historical["source_version"] is None
        checked(client.put(url + "/files/rtl/fifo.sv?revision_id=" + rid, json={"text": "module fifo; endmodule"},
                           headers={"If-Match": response.headers["ETag"]}), 422)
        current = client.get(url + "/files/rtl/fifo.sv")
        checked(client.put(url + "/files/rtl/fifo.sv", json={"text": body.files[0].text + "// 后续草稿\n"},
                           headers={"If-Match": current.headers["ETag"]}))
        assert client.get(export_url).content == original.content
        assert checked(client.get(url + "/files/rtl/fifo.sv?revision_id=" + rid)) == historical


def test_new_file_rename_delete_and_untrusted_paths(storage):
    scope, design, _, service = create(storage)
    adopt(service, scope, design)
    url = base(scope, design)
    with client_for(storage, scope) as (client, _, _):
        source = client.get(url + "/draft")
        added = checked(client.put(url + "/files/rtl/adder.sv", json={"text": "module adder; endmodule\r\n"},
                                   headers={"If-Match": source.headers["ETag"]}))
        assert added["draft"]["compile_order"][-1] == "rtl/adder.sv"
        file = client.get(url + "/files/rtl/adder.sv")
        renamed = checked(client.patch(url + "/files/rtl/adder.sv", json={"target": "rtl/helper.sv"},
                                       headers={"If-Match": file.headers["ETag"]}))
        assert renamed["draft"]["compile_order"][-1] == "rtl/helper.sv"
        assert renamed["draft"]["files"][-1]["artifact"]["filename"] == "helper.sv"
        checked(client.get(url + "/files/rtl/adder.sv"), 404)
        file = client.get(url + "/files/rtl/helper.sv")
        removed = checked(client.delete(url + "/files/rtl/helper.sv", headers={"If-Match": file.headers["ETag"]}))
        assert len(removed["draft"]["files"]) == 1
        for target in ("../bad.sv", "/tmp/bad.sv", "rtl/CON.sv", "rtl/aux.sv", "rtl/UPPER.SV", "rtl\\escape.sv"):
            response = client.get(url + "/files/rtl/fifo.sv")
            checked(client.patch(url + "/files/rtl/fifo.sv", json={"target": target},
                                 headers={"If-Match": response.headers["ETag"]}), 422)


def test_real_cookie_csrf_role_revocation_and_cross_scope(storage):
    scope, design, _, service = create(storage)
    adopt(service, scope, design)
    url = base(scope, design)
    with client_for(storage, scope) as (client, sessions, issued):
        source = client.get(url + "/draft")
        checked(client.put(url + "/draft", json=source.json()["draft"],
                           headers={"If-Match": source.headers["ETag"], "X-CSRF-Token": "wrong"}), 401)
        viewer = "user:viewer-" + uuid4().hex[:8]
        with client_for(storage, scope, subject=viewer, role=Role.VIEWER) as (other, _, _):
            checked(other.get(url + "/draft"), 404)
            SpaceAdminStore(storage.database).set_workspace_visibility(scope, WorkspaceVisibility.SHARED)
            checked(other.get(url + "/draft"))
            checked(other.put(url + "/draft", json=source.json()["draft"],
                              headers={"If-Match": source.headers["ETag"]}), 403)
        other_scope, _, _, _ = create(storage)
        SpaceAdminStore(storage.database).upsert_membership(ACTOR, other_scope, Role.DEVELOPER)
        cross = url.replace(scope.workspace, other_scope.workspace)
        checked(client.get(cross + "/draft"), 404)
        sessions.revoke(issued.token)
        checked(client.get(url + "/draft"), 401)


def test_bad_object_blocks_http_reads_and_export(storage):
    scope, design, _, service = create(storage)
    adopt(service, scope, design)
    url = base(scope, design)
    with client_for(storage, scope) as (client, _, _):
        committed = checked(client.post(url + "/revisions", json=commit_payload(client, url),
                                        headers={"Idempotency-Key": "tamper"}), 201)
        rid = committed["revision"]["revision_id"]
        _, source = service.read(scope=scope, design_id=design.design_id, kind="source")
        artifact = source.files[0].artifact
        original = storage.artifacts.read_bytes(artifact)
        backend = storage.artifacts.backend
        try:
            backend.put(artifact.relative_path, b"tampered", media_type=artifact.media_type)
            for endpoint in ("/draft", "/files/rtl/fifo.sv", "/revisions/" + rid,
                             "/revisions/" + rid + "/diff/" + rid, "/exports?revision_id=" + rid):
                rejected = client.get(url + endpoint)
                assert rejected.status_code == 500 and rejected.json()["code"] == "ARTIFACT_INTEGRITY_ERROR"
        finally:
            backend.put(artifact.relative_path, original, media_type=artifact.media_type)


def test_openapi_exposes_both_contracts_without_replacing_legacy(storage):
    scope, _, _, _ = create(storage)
    with client_for(storage, scope) as (client, _, _):
        schema = client.get("/openapi.json").json()
        path = "/api/v3/workspaces/{tenant}/{project}/{workspace}/designs/{design_id}/draft"
        content = schema["paths"][path]["put"]["requestBody"]["content"]
        assert content["application/json"]["schema"]["$ref"].endswith("DesignDraftBody")
        assert content[IDE_MEDIA_TYPE]["schema"]["$ref"].endswith("SourceDraft")
        structure = schema["paths"][path.replace("/draft", "/structure/draft")]["get"]
        assert {param["name"] for param in structure["parameters"] if param["in"] == "path"} == {
            "tenant", "project", "workspace", "design_id",
        }
        diff = schema["paths"][path.replace("/draft", "/revisions/{base_revision_id}/diff/{compare_revision_id}")]
        content = diff["get"]["responses"]["200"]["content"]
        assert content["application/json"]["schema"]["$ref"].endswith("/RevisionDiff")
        assert content[IDE_MEDIA_TYPE]["schema"]["$ref"].endswith("/AssetRevisionDiff")


def commit_http(client, url, key):
    return checked(client.post(url + "/revisions", json=commit_payload(client, url),
                               headers={"Idempotency-Key": key}), 201)["revision"]["revision_id"]


def test_pinned_diff_layout_source_configuration_and_cross_design(storage):
    scope, design, body, service = create(storage)
    adopt(service, scope, design)
    url = base(scope, design)
    with client_for(storage, scope) as (client, _, _):
        first = commit_http(client, url, "diff-first")
        stale = commit_payload(client, url)
        original_source = checked(client.get(url + "/draft"))
        response = client.get(url + "/structure/draft")
        graph = response.json()["draft"]
        graph["blocks"]["b1"]["x"] += 12
        saved = checked(client.put(url + "/structure/draft", json=graph,
                                   headers={"If-Match": response.headers["ETag"]}))
        assert saved["structure_version"] == 1
        assert checked(client.get(url + "/draft")) == original_source
        checked(client.post(url + "/revisions", json=stale, headers={"Idempotency-Key": "stale-graph"}), 412)
        layout = commit_http(client, url, "diff-layout")
        diff_url = url + "/revisions/" + first + "/diff/" + layout
        difference = checked(client.get(diff_url))
        assert not difference["identical"] and not difference["files"] and not difference["configuration"]
        assert difference["structure"]["document_changed"] and not difference["structure"]["semantic_changed"]
        assert difference["structure"]["blocks"][0]["fields"][0]["path"] == "/x"
        response = client.get(url + "/files/rtl/fifo.sv")
        checked(client.put(url + "/files/rtl/fifo.sv", json={"text": body.files[0].text + "// 新修订\r\n"},
                           headers={"If-Match": response.headers["ETag"]}))
        response = client.get(url + "/draft")
        source = response.json()["draft"]
        source["parameters"]["DEPTH"] = 32
        checked(client.put(url + "/draft", json=source, headers={"If-Match": response.headers["ETag"]}))
        updated = commit_http(client, url, "diff-source")
        full = checked(client.get(url + "/revisions/" + layout + "/diff/" + updated))
        assert full["files"][0]["text_changed"] and full["files"][0]["hunks"]
        assert full["files"][0]["omitted_reason"] is None
        assert full["configuration"] == [{"path": "/parameters/DEPTH", "before_exists": True,
                                          "after_exists": True, "before": 16, "after": 32}]
        assert not full["structure"]["document_changed"]
        assert checked(client.get(diff_url)) == difference
        same = checked(client.get(url + "/revisions/" + updated + "/diff/" + updated))
        assert same["identical"] and not same["files"] and not same["configuration"]
        other_scope, other_design, _, other_service = create(storage)
        adopt(other_service, other_scope, other_design)
        with client_for(storage, other_scope) as (other, _, _):
            other_id = commit_http(other, base(other_scope, other_design), "other")
        checked(client.get(url + "/revisions/" + updated + "/diff/" + other_id), 404)


def test_legacy_revision_export_and_diff_keep_absent_structure(storage):
    scope, design, body, service = create(storage)
    ledger = RevisionLedgerStore(storage.database)
    legacy = RevisionLedgerService(ledger, storage.artifacts)
    old = legacy.commit(scope=scope, design=design, body=body, expected_draft_version=0,
                        actor=ACTOR, now=datetime.now(UTC), message="旧身份")
    rid = old.revision.design_revision_id
    adopt(service, scope, design)
    url = base(scope, design)
    with client_for(storage, scope) as (client, _, _):
        detail = checked(client.get(url + "/revisions/" + rid))
        assert detail["identity_schema"] == 1 and detail["structure"]["presence"] == "legacy_absent"
        assert not detail["structure"]["blocks"]
        response = client.get(url + "/exports?revision_id=" + rid)
        assert response.status_code == 200
        with ZipFile(io.BytesIO(response.content)) as archive:
            assert archive.read("files/rtl/fifo.sv") == body.files[0].text.encode("utf-8")
            assert json.loads(archive.read("structure.json"))["presence"] == "legacy_absent"
            assert json.loads(archive.read("design.json"))["identity_schema"] == 1
        fresh = commit_http(client, url, "new-identity")
        result = checked(client.get(url + "/revisions/" + rid + "/diff/" + fresh))
        assert result["before"]["identity_schema"] == 1 and result["after"]["identity_schema"] == 2
        assert not result["files"] and result["structure"]["before_presence"] == "legacy_absent"
        assert result["structure"]["after_presence"] == "present" and len(result["structure"]["blocks"]) == 2
        old_diff = client.get(url + "/revisions/" + rid + "/diff/" + rid, headers={"Accept": "application/json"})
        assert old_diff.status_code == 200 and old_diff.json()["identical"]


def test_real_application_assembly_auth_errors_and_product_routes(storage):
    scope, design, body, service = create(storage)
    adopt(service, scope, design)
    url = base(scope, design)
    with client_for(storage, scope, full_app=True) as (client, _, _):
        response = client.get(url + "/draft")
        source = checked(response)
        assert response.headers["Content-Type"] == IDE_MEDIA_TYPE
        assert source["draft"]["schema"] == 4
        checked(client.put(url + "/draft", json=source["draft"]), 428)
        bad = client.put(url + "/files/rtl/fifo.sv", json={"text": ""},
                         headers={"If-Match": response.headers["ETag"]})
        checked(bad, 422)
        assert "input" not in bad.json()
        rid = commit_http(client, url, "assembled-commit")
        assert checked(client.get(url + "/revisions/" + rid))["identity_schema"] == 2
        assert checked(client.get(url + "/files/rtl/fifo.sv?revision_id=" + rid))["text"] == body.files[0].text
        assert checked(client.get(url + "/revisions/" + rid + "/diff/" + rid))["identical"]
        assert client.get(url + "/exports?revision_id=" + rid).status_code == 200
        schema = client.get("/openapi.json")
        assert schema.status_code == 200 and schema.json()["x-chipdesign-ide-media-type"] == IDE_MEDIA_TYPE
        client.cookies.clear()
        checked(client.get(url + "/draft"), 401)


def restore_payload(preview):
    pair = preview["current"]
    return {"schema": 1, "confirmation": True, "accept_legacy_absent": False,
            "source": {"version": pair["source"]["source_version"], "checksum": pair["source"]["checksum"]},
            "structure": {"version": pair["structure"]["structure_version"],
                          "checksum": pair["structure"]["checksum"]}}


def test_restore_http_preview_replay_and_explicit_commit_in_real_app(storage):
    scope, design, _, service = create(storage)
    adopt(service, scope, design)
    url = base(scope, design)
    with client_for(storage, scope, full_app=True) as (client, _, _):
        first = commit_http(client, url, "first")
        response = client.get(url + "/structure/draft")
        graph = response.json()["draft"]
        graph["blocks"]["b1"]["x"] += 12
        checked(client.put(url + "/structure/draft", json=graph, headers={"If-Match": response.headers["ETag"]}))
        second = commit_http(client, url, "second")
        before = storage.artifacts.manifest(f"design-{design.design_id}")
        endpoint = url + "/revisions/" + first
        response = client.post(endpoint + "/restore-preview")
        preview = checked(response)
        assert preview["target_source"]["base_revision_id"] == first
        assert preview["current"]["structure"]["draft"]["blocks"]["b1"]["x"] == graph["blocks"]["b1"]["x"]
        assert preview["target_structure"]["blocks"]["b1"]["x"] != graph["blocks"]["b1"]["x"]
        assert not preview["requires_legacy_absent_confirmation"]
        assert storage.artifacts.manifest(f"design-{design.design_id}") == before
        headers = {"If-Match": response.headers["ETag"], "Idempotency-Key": "restore-once"}
        payload = restore_payload(preview)
        checked(client.post(endpoint + "/restore", json=payload, headers={"Idempotency-Key": "restore-once"}), 428)
        checked(client.post(endpoint + "/restore", json=payload, headers={"If-Match": response.headers["ETag"]}), 422)
        checked(client.post(endpoint + "/restore", json={**payload, "confirmation": False}, headers=headers), 422)
        checked(client.post(endpoint + "/restore", json=payload,
                            headers={**headers, "X-CSRF-Token": "invalid"}), 401)
        result = checked(client.post(endpoint + "/restore", json=payload, headers=headers))
        assert result["drafts"]["source"]["source_version"] == 1
        assert result["drafts"]["structure"]["structure_version"] == 2
        ledger = RevisionLedgerStore(storage.database)
        assert ledger.count_revisions(scope=scope, design_id=design.design_id) == 2
        assert ledger.head(scope=scope, design_id=design.design_id).design_revision_id == second
        response = client.get(url + "/draft")
        changed = response.json()["draft"]
        changed["parameters"]["DEPTH"] = 32
        checked(client.put(url + "/draft", json=changed, headers={"If-Match": response.headers["ETag"]}))
        assert checked(client.post(endpoint + "/restore", json=payload, headers=headers)) == result
        assert checked(client.get(url + "/draft"))["draft"]["parameters"]["DEPTH"] == 32
        checked(client.post(endpoint + "/restore", json={**payload, "accept_legacy_absent": True},
                            headers=headers), 409)
        checked(client.post(endpoint + "/restore", json=payload,
                            headers={**headers, "Idempotency-Key": "different"}), 412)
        newest = commit_http(client, url, "explicit-after-restore")
        detail = checked(client.get(url + "/revisions/" + newest))
        assert detail["seq"] == 3 and detail["parent_revision_id"] == second
        assert detail["source"]["base_revision_id"] == first
        assert detail["structure"] == preview["target_structure"]
    with client_for(storage, scope, full_app=True) as (client, _, _):
        assert checked(client.post(endpoint + "/restore", json=payload, headers=headers)) == result


@pytest.mark.parametrize("kind", ["source", "structure"])
def test_restore_http_rejects_changed_either_draft(storage, kind):
    scope, design, _, service = create(storage)
    adopt(service, scope, design)
    url = base(scope, design)
    with client_for(storage, scope) as (client, _, _):
        rid = commit_http(client, url, "base")
        endpoint = url + "/revisions/" + rid
        response = client.post(endpoint + "/restore-preview")
        preview = checked(response)
        pair = preview["current"]
        draft_url = url + ("/draft" if kind == "source" else "/structure/draft")
        checked(client.put(draft_url, json=pair[kind]["draft"], headers={"If-Match": pair[kind + "_etag"]}))
        checked(client.post(endpoint + "/restore", json=restore_payload(preview),
                            headers={"If-Match": response.headers["ETag"], "Idempotency-Key": "stale"}), 412)
        other = "structure" if kind == "source" else "source"
        other_url = url + ("/draft" if other == "source" else "/structure/draft")
        assert checked(client.get(other_url)) == pair[other]


def test_restore_legacy_http_confirmation_permissions_and_cross_design(storage):
    scope, design, body, service = create(storage)
    ledger = RevisionLedgerStore(storage.database)
    old = RevisionLedgerService(ledger, storage.artifacts).commit(
        scope=scope, design=design, body=body, expected_draft_version=0, actor=ACTOR, now=datetime.now(UTC),
    ).revision
    adopt(service, scope, design)
    url = base(scope, design)
    endpoint = url + "/revisions/" + old.design_revision_id
    with client_for(storage, scope) as (client, _, _):
        response = client.post(endpoint + "/restore-preview")
        preview = checked(response)
        assert preview["requires_legacy_absent_confirmation"] and not preview["target_structure"]["blocks"]
        payload = restore_payload(preview)
        headers = {"If-Match": response.headers["ETag"], "Idempotency-Key": "legacy"}
        checked(client.post(endpoint + "/restore", json=payload, headers=headers), 422)
        SpaceAdminStore(storage.database).set_workspace_visibility(scope, WorkspaceVisibility.SHARED)
        with client_for(storage, scope, subject="user:restore-viewer", role=Role.VIEWER) as (viewer, _, _):
            checked(viewer.post(endpoint + "/restore-preview"))
            checked(viewer.post(endpoint + "/restore", json=payload, headers=headers), 403)
        other_scope, other_design, _, other_service = create(storage)
        adopt(other_service, other_scope, other_design)
        with client_for(storage, other_scope) as (other, _, _):
            foreign = base(other_scope, other_design) + "/revisions/" + old.design_revision_id
            checked(other.post(foreign + "/restore-preview"), 404)
            checked(other.post(foreign + "/restore", json=payload, headers=headers), 412)
        result = checked(client.post(endpoint + "/restore", json={**payload, "accept_legacy_absent": True},
                                     headers=headers))
        assert result["drafts"]["structure"]["draft"]["presence"] == "legacy_absent"
        assert ledger.count_revisions(scope=scope, design_id=design.design_id) == 1
        rid = commit_http(client, url, "after-legacy")
        assert checked(client.get(url + "/revisions/" + rid))["structure"]["presence"] == "legacy_absent"


def designs_base(scope: ResourceScope) -> str:
    return f"/api/v3/workspaces/{scope.tenant}/{scope.project}/{scope.workspace}/designs"


def http_workspace(storage) -> ResourceScope:
    scope = ResourceScope.workspace_scope("assets", "p", f"w-http-{uuid4().hex[:8]}", ACTOR)
    SpaceAdminStore(storage.database).create_workspace(
        scope.tenant, scope.project, scope.workspace, scope.owner, "HTTP 新建测试工作区",
    )
    return scope


def test_http_create_blank_template_idempotent_and_view(storage):
    scope = http_workspace(storage)
    with client_for(storage, scope) as (client, _, _):
        blank = {"schema": 1, "design_key": "http-blank", "top_module": "top1",
                 "description": "HTTP 新建", "tags": ["ide", "blank"]}
        checked(client.post(designs_base(scope), json=blank), 422)  # 缺少幂等键
        response = client.post(designs_base(scope), json=blank, headers={"Idempotency-Key": "http-1"})
        created = checked(response, 201)
        assert created["design_key"] == "http-blank" and created["top_module"] == "top1"
        assert created["status"] == "active" and created["draft_authority"] == "assets"
        assert created["metadata_version"] == 0 and created["head_revision_id"] is None
        assert created["metadata"]["description"] == "HTTP 新建"
        assert created["metadata"]["tags"] == ["ide", "blank"]
        etag = response.headers["ETag"]
        assert etag.startswith('"ide-v1-')
        replay = client.post(designs_base(scope), json=blank, headers={"Idempotency-Key": "http-1"})
        assert checked(replay, 200) == created and replay.headers["ETag"] == etag
        # 同正文换幂等键仍是 design_key 业务冲突。
        checked(client.post(designs_base(scope), json=blank, headers={"Idempotency-Key": "http-2"}), 409)
        design_url = designs_base(scope) + "/" + created["design_id"]
        viewed = client.get(design_url)
        assert checked(viewed) == created and viewed.headers["ETag"] == etag
        source = checked(client.get(design_url + "/draft"))
        assert source["source_version"] == 0 and source["draft"]["files"] == []
        assert source["draft"]["entry_file"] is None and source["draft"]["parameters"] == {}
        template = {"schema": 1, "design_key": "http-fifo", "mode": "template", "template": "fifo"}
        response = client.post(designs_base(scope), json=template, headers={"Idempotency-Key": "http-3"})
        fifo = checked(response, 201)
        assert fifo["top_module"] == "fifo"
        assert fifo["metadata"]["template_source"] == "registry:fifo:legacy"
        fifo_url = designs_base(scope) + "/" + fifo["design_id"]
        source = checked(client.get(fifo_url + "/draft"))
        profile = get_design_profile("fifo", root=repository_root())
        assert source["draft"]["entry_file"] == "rtl/fifo.sv"
        assert source["draft"]["parameters"] == dict(profile.parameter_values)
        golden = (repository_root() / "examples/fifo/rtl/fifo.sv").read_bytes().decode("utf-8")
        assert checked(client.get(fifo_url + "/files/rtl/fifo.sv"))["text"] == golden


def test_http_design_patch_cas_archive_protection_and_legacy_view(storage):
    scope, design, _, service = create(storage)
    url = base(scope, design)
    with client_for(storage, scope) as (client, _, _):
        legacy = checked(client.get(url))
        assert legacy["draft_authority"] == "legacy" and legacy["metadata_version"] == 0
        assert legacy["metadata"] == {"description": "", "category": "", "tags": [], "template_source": None}
    adopt(service, scope, design)
    with client_for(storage, scope) as (client, _, _):
        checked(client.patch(url, json={"schema": 1, "description": "x"}), 428)
        checked(client.patch(url, json={"schema": 1, "description": "x"}, headers={"If-Match": "*"}), 422)
        first_etag = client.get(url).headers["ETag"]
        response = client.patch(url, json={"schema": 1, "display_name": "重命名", "tags": ["a", "b"]},
                                headers={"If-Match": first_etag})
        patched = checked(response)
        assert patched["metadata_version"] == 1 and patched["display_name"] == "重命名"
        assert patched["metadata"]["tags"] == ["a", "b"]
        second_etag = response.headers["ETag"]
        assert second_etag != first_etag
        checked(client.patch(url, json={"schema": 1, "category": "ip"},
                             headers={"If-Match": first_etag}), 412)
        response = client.patch(url, json={"schema": 1, "status": "archived"}, headers={"If-Match": second_etag})
        archived = checked(response)
        assert archived["status"] == "archived" and archived["metadata_version"] == 2
        archive_etag = response.headers["ETag"]
        # 归档后：metadata 不能改（除恢复 active），草稿不能写。
        checked(client.patch(url, json={"schema": 1, "description": "归档后编辑"},
                             headers={"If-Match": archive_etag}), 409)
        draft_response = client.get(url + "/draft")
        checked(client.put(url + "/draft", json=draft_response.json()["draft"],
                           headers={"If-Match": draft_response.headers["ETag"]}), 409)
        response = client.patch(url, json={"schema": 1, "status": "active"}, headers={"If-Match": archive_etag})
        restored = checked(response)
        assert restored["status"] == "active" and restored["metadata_version"] == 3
        active_etag = response.headers["ETag"]
        changed = draft_response.json()["draft"]
        changed["parameters"]["DEPTH"] = 32
        saved = checked(client.put(url + "/draft", json=changed,
                                   headers={"If-Match": draft_response.headers["ETag"]}))
        assert saved["source_version"] == 1
        SpaceAdminStore(storage.database).set_workspace_visibility(scope, WorkspaceVisibility.SHARED)
        with client_for(storage, scope, subject="user:meta-viewer", role=Role.VIEWER) as (viewer, _, _):
            checked(viewer.get(url))
            checked(viewer.patch(url, json={"schema": 1, "description": "x"},
                                 headers={"If-Match": active_etag}), 403)
        checked(client.get(base(scope, design).replace(design.design_id, "f" * 32)), 404)


def test_http_generation_validate_preview_apply_and_idempotent_replay(storage):
    scope = http_workspace(storage)
    with client_for(storage, scope, generation_llm=ScriptedLLM([RTL, RTL])) as (client, _, _):
        # HTTP 新建空白设计：双草稿均为 version 0 空文档，结构画布为空。
        blank = {"schema": 1, "design_key": "http-gen", "top_module": "fifo",
                 "description": "生成闭环测试", "tags": ["ide", "gen"]}
        created = checked(client.post(designs_base(scope), json=blank,
                                      headers={"Idempotency-Key": "gen-design"}), 201)
        assert created["draft_authority"] == "assets"
        url = designs_base(scope) + "/" + created["design_id"]
        # 空画布：validate 给出诊断与双草稿前置条件。
        empty = checked(client.post(url + "/structure/validate"))
        assert empty["ok"] is False and empty["diagnostics"]
        assert empty["source"]["version"] == 0 and empty["structure"]["version"] == 0
        # 写入结构草稿后 validate 通过（lint 零 issue）。
        s_response = client.get(url + "/structure/draft")
        checked(s_response)
        payload = _structure().payload()
        payload["design_id"] = created["design_id"]
        saved = checked(client.put(url + "/structure/draft", json=payload,
                                   headers={"If-Match": s_response.headers["ETag"]}))
        assert saved["structure_version"] == 1
        valid = checked(client.post(url + "/structure/validate"))
        assert valid["ok"] is True and valid["diagnostics"] == []
        assert valid["source"]["version"] == 0 and valid["structure"]["version"] == 1
        assert valid["structure_semantic_checksum"]
        # 预览：幂等键缺失 422；同键重放读回同一会话，不重复消耗模型。
        checked(client.post(url + "/generate", json={"schema": 1, "requirement": "8 位同步 FIFO 寄存器输出"}), 422)
        preview = client.post(url + "/generate", json={"schema": 1, "requirement": "8 位同步 FIFO 寄存器输出"},
                              headers={"Idempotency-Key": "http-gen-1"})
        body = checked(preview, 201)
        assert len(body["generation_id"]) == 32 and body["generator_version"] == "diagram-rtl@1"
        assert body["spec_source"] == "requirement" and body["provenance"]
        assert [item["path"] for item in body["files"]] == ["fifo.sv"]
        assert "module fifo(" in body["files"][0]["text"]
        assert body["entry_suggestion"] == "fifo.sv"
        assert body["source"]["version"] == 0 and body["structure"]["version"] == 1
        assert body["conflicts"] == [] and body["warnings"] == []
        gen_etag = preview.headers["ETag"]
        assert gen_etag.startswith('"ide-v1-')
        replay = client.post(url + "/generate", json={"schema": 1, "requirement": "8 位同步 FIFO 寄存器输出"},
                             headers={"Idempotency-Key": "http-gen-1"})
        assert checked(replay, 200) == body and replay.headers["ETag"] == gen_etag
        assert checked(client.get(url + "/generations/" + body["generation_id"])) == body
        # 应用：缺 If-Match 428；If-Match 绑定声明的源码草稿版本，真实双 CAS 在领域服务内。
        draft_response = client.get(url + "/draft")
        draft_view = checked(draft_response)
        structure_pre = {"version": saved["structure_version"], "checksum": saved["checksum"]}
        apply_payload = {"schema": 1, "generation_id": body["generation_id"],
                         "source": {"version": draft_view["source_version"], "checksum": draft_view["checksum"]},
                         "structure": structure_pre}
        checked(client.post(url + "/generation-applications", json=apply_payload), 428)
        applied = checked(client.post(url + "/generation-applications", json=apply_payload,
                                      headers={"If-Match": draft_response.headers["ETag"],
                                               "Idempotency-Key": "http-apply-1"}), 200)
        assert applied["applied"] == ["fifo.sv"] and applied["replaced"] == [] and applied["divergent"] == []
        assert applied["source_version"] == 1 and applied["source_checksum"]
        # 同键重放读回原回执；草稿推进后仍 200（幂等回执不依赖实时状态）。
        replayed = client.post(url + "/generation-applications", json=apply_payload,
                               headers={"If-Match": draft_response.headers["ETag"],
                                        "Idempotency-Key": "http-apply-1"})
        assert checked(replayed, 200) == applied
        merged = checked(client.get(url + "/draft"))
        assert [item["path"] for item in merged["draft"]["files"]] == ["fifo.sv"]
        assert merged["draft"]["entry_file"] == "fifo.sv"
        assert merged["divergent_files"] == []
        # 过期声明：HTTP If-Match 与声明一致，但 DB CAS 发现草稿已推进 → 412。
        stale = {"schema": 1, "generation_id": body["generation_id"],
                 "source": {"version": draft_view["source_version"], "checksum": draft_view["checksum"]},
                 "structure": structure_pre}
        checked(client.post(url + "/generation-applications", json=stale,
                            headers={"If-Match": draft_response.headers["ETag"],
                                     "Idempotency-Key": "http-apply-stale"}), 412)
        # 二次生成同名候选，不 overwrite → 409；回执未登记，同键重试仍 409。
        second = client.post(url + "/generate", json={"schema": 1, "requirement": "再次生成同名候选"},
                             headers={"Idempotency-Key": "http-gen-2"})
        second_body = checked(second, 201)
        assert second_body["generation_id"] != body["generation_id"]
        current = client.get(url + "/draft")
        current_view = checked(current)
        conflict_payload = {"schema": 1, "generation_id": second_body["generation_id"],
                            "source": {"version": current_view["source_version"],
                                       "checksum": current_view["checksum"]},
                            "structure": structure_pre, "overwrite": False}
        for _ in range(2):
            checked(client.post(url + "/generation-applications", json=conflict_payload,
                                headers={"If-Match": current.headers["ETag"],
                                         "Idempotency-Key": "http-apply-2"}), 409)


def apply_body(version, checksum, **extra):
    return {"schema": 1, "source": {"version": version, "checksum": checksum}, **extra}


def test_http_import_preview_apply_replay_and_stale_cas(storage):
    scope, design, _, service = create(storage)
    adopt(service, scope, design)
    url = base(scope, design)
    archive = _zip(("rtl/alpha.sv", b"module alpha; endmodule\n"), ("rtl/defs.svh", b"`define W 8\n"))
    with client_for(storage, scope) as (client, _, _):
        draft = client.get(url + "/draft")
        view = checked(draft)
        version, checksum, etag = view["source_version"], view["checksum"], draft.headers["ETag"]
        # 空正文拒绝；预检接受流式 ZIP，单 source+header 时入口建议为该 source。
        checked(client.post(url + "/imports", content=b""), 422)
        preview = client.post(url + "/imports", content=archive, headers={"Content-Type": "application/zip"})
        body = checked(preview, 201)
        assert body["design_id"] == design.design_id and body["entry_suggestion"] == "rtl/alpha.sv"
        assert {f["path"] for f in body["files"]} == {"rtl/alpha.sv", "rtl/defs.svh"}
        assert all(f["checksum"].startswith("sha256:") for f in body["files"])
        assert preview.headers["ETag"].startswith('"ide-v1-')
        import_id = body["import_id"]
        assert checked(client.get(url + "/imports/" + import_id)) == body
        checked(client.get(url + "/imports/" + "f" * 32), 404)
        # 缺 If-Match → 428；缺 Idempotency-Key → 422。
        checked(client.post(url + "/imports/" + import_id + "/apply", json=apply_body(version, checksum)), 428)
        checked(client.post(url + "/imports/" + import_id + "/apply", json=apply_body(version, checksum),
                            headers={"If-Match": etag}), 422)
        # 成功应用：两个文件都并入草稿，入口需显式提供（多源）。
        applied = checked(client.post(url + "/imports/" + import_id + "/apply",
                                      json=apply_body(version, checksum, entry_file="rtl/alpha.sv"),
                                      headers={"If-Match": etag, "Idempotency-Key": "apply-1"}))
        assert sorted(applied["applied"]) == ["rtl/alpha.sv", "rtl/defs.svh"]
        assert applied["source_version"] == version + 1 and applied["source_checksum"].startswith("sha256:")
        merged = checked(client.get(url + "/draft"))
        assert {f["path"] for f in merged["draft"]["files"]} >= {"rtl/alpha.sv", "rtl/defs.svh"}
        assert merged["draft"]["entry_file"] == "rtl/alpha.sv"
        # 幂等重放：绑定请求声明的期望版本，即使 DB 已推进也读回原回执。
        replay = checked(client.post(url + "/imports/" + import_id + "/apply",
                                     json=apply_body(version, checksum, entry_file="rtl/alpha.sv"),
                                     headers={"If-Match": etag, "Idempotency-Key": "apply-1"}))
        assert replay == applied
        # 真实 DB CAS：声明旧版本但草稿已推进 → 服务层 412（非路由声明绑定）。
        third = checked(client.post(url + "/imports", content=_zip(("rtl/gamma.sv", b"module g; endmodule\n"))), 201)
        checked(client.post(url + "/imports/" + third["import_id"] + "/apply", json=apply_body(version, checksum),
                            headers={"If-Match": etag, "Idempotency-Key": "stale"}), 412)
        # 同名冲突默认拒绝覆盖；当前草稿读回后 overwrite 才放行。
        clash = checked(client.post(url + "/imports", content=_zip(("rtl/alpha.sv", b"module a2; endmodule\n"))), 201)
        assert clash["conflicts"] == ["rtl/alpha.sv"]
        fresh = client.get(url + "/draft")
        fv, fc, fe = fresh.json()["source_version"], fresh.json()["checksum"], fresh.headers["ETag"]
        checked(client.post(url + "/imports/" + clash["import_id"] + "/apply", json=apply_body(fv, fc),
                            headers={"If-Match": fe, "Idempotency-Key": "clash"}), 409)
        overwritten = checked(client.post(url + "/imports/" + clash["import_id"] + "/apply",
                                          json=apply_body(fv, fc, overwrite=True),
                                          headers={"If-Match": fe, "Idempotency-Key": "overwrite"}))
        assert overwritten["applied"] == ["rtl/alpha.sv"] and overwritten["source_version"] == fv + 1


def test_http_import_requires_authority_and_blocks_dangerous(storage):
    scope, design, _, service = create(storage)
    url = base(scope, design)
    archive = _zip(("rtl/ok.sv", b"module ok; endmodule\n"))
    with client_for(storage, scope) as (client, _, _):
        # 未切换独立草稿 authority → 409，不假装成功。
        checked(client.post(url + "/imports", content=archive), 409)
    adopt(service, scope, design)
    with client_for(storage, scope) as (client, _, _):
        # Zip Slip、非 ZIP 字节、加密成员均在预检 422。
        checked(client.post(url + "/imports", content=_zip(("../escape.sv", b"x\n"))), 422)
        checked(client.post(url + "/imports", content=b"not-a-zip-archive-at-all"), 422)
        # 入口不属于导入后的 source 清单 → 422。
        preview = checked(client.post(url + "/imports", content=archive), 201)
        draft = client.get(url + "/draft")
        body = draft.json()
        bad = apply_body(body["source_version"], body["checksum"], entry_file="rtl/missing.sv")
        checked(client.post(url + "/imports/" + preview["import_id"] + "/apply", json=bad,
                            headers={"If-Match": draft.headers["ETag"], "Idempotency-Key": "bad-entry"}), 422)


def test_http_project_metadata_and_batch_migration(storage):
    scope, design, _, _ = create(storage)
    purl = f"/api/v3/projects/{scope.tenant}/{scope.project}"
    murl = f"/api/v3/workspaces/{scope.tenant}/{scope.project}/{scope.workspace}/designs/migrate-legacy"
    with client_for(storage, scope, role=Role.PROJECT_ADMIN) as (client, _, _):
        # Project metadata：GET 读计数与 ETag；PATCH 缺 If-Match 428，携带后推进版本。
        view = checked(client.get(purl))
        assert view["metadata_version"] == 0 and view["design_count"] >= 1
        etag = client.get(purl).headers["ETag"]
        assert client.get(purl).headers["ETag"] == etag
        assert client.patch(purl, json={"schema": 1, "description": "企业项目"}).status_code == 428
        patched = checked(client.patch(purl, json={"schema": 1, "description": "企业项目"},
                                       headers={"If-Match": etag}))
        assert patched["metadata"]["description"] == "企业项目" and patched["metadata_version"] == 1
        acts = checked(client.get(purl + "/activities"))
        assert acts["items"][0]["action"] == "edit_project" and acts["items"][0]["subject"] == ACTOR
        # 批量迁移：缺幂等键 422 → 唯一 legacy 设计入库双草稿 → 同键重放读回原回执。
        assert client.post(murl).status_code == 422
        batch = checked(client.post(murl, headers={"Idempotency-Key": "batch-1"}))
        assert batch["replayed"] is False and batch["migrated"] == [design.design_id]
        assert batch["failed"] == [] and batch["remaining"] == 0
        replay = checked(client.post(murl, headers={"Idempotency-Key": "batch-1"}))
        assert replay["replayed"] is True and replay["migrated"] == batch["migrated"]
    # 批量迁移是管理动作：可见但非管理主体的其他用户被拒。
    SpaceAdminStore(storage.database).set_workspace_visibility(scope, WorkspaceVisibility.SHARED)
    with client_for(storage, scope, subject="user:no-admin") as (client, _, _):
        checked(client.post(murl, headers={"Idempotency-Key": "batch-2"}), 403)


def test_design_list_filters_sorts_and_signs_cursor(storage):
    scope, _, _, _ = create(storage)
    url = designs_url(scope)
    with client_for(storage, scope) as (client, _, _):
        # create() 已在该工作区放了一个 legacy 设计；列表必须连它一起如实返回。
        baseline = {item["design_key"] for item in checked(client.get(url + "?limit=200"))["items"]}
        assert baseline
        keys = {create_empty(client, scope, index)["design_key"] for index in range(4)}
        expected = baseline | keys
        total = len(expected)

        # 稳定 keyset：逐页拼接不重不漏，顺序严格按 (created_at, design_id) 降序。
        pages, cursor = [], None
        while True:
            query = "?limit=2" + (f"&cursor={cursor}" if cursor else "")
            page = checked(client.get(url + query))
            pages.append(page)
            if not page["has_more"]:
                break
            cursor = page["next_cursor"]
        assert len(pages) == (total + 1) // 2 and all(page["count"] == total for page in pages)
        items = [item for page in pages for item in page["items"]]
        assert {item["design_key"] for item in items} == expected
        order = [(item["created_at"], item["design_id"]) for item in items]
        assert order == sorted(order, reverse=True)

        # 搜索走 INSTR：字面量 % 不会变成通配符。
        assert [item["design_key"] for item in checked(client.get(url + "?q=p2-list-2"))["items"]] == ["p2-list-2"]
        assert checked(client.get(url + "?q=%25"))["count"] == 0
        assert {item["design_key"] for item in checked(client.get(url + "?category=ip"))["items"]} == {
            "p2-list-1", "p2-list-3"}
        assert [item["design_key"] for item in checked(client.get(url + "?tag=golden"))["items"]] == ["p2-list-1"]

        # 游标签名 + 绑定：篡改、换过滤、换排序都必须重新查询。
        first = checked(client.get(url + "?limit=1"))
        token = first["next_cursor"]
        assert len(checked(client.get(url + f"?limit=1&cursor={token}"))["items"]) == 1
        tampered = token[:-2] + ("aa" if token[-2:] != "aa" else "bb")
        checked(client.get(url + f"?limit=1&cursor={tampered}"), 422)
        checked(client.get(url + f"?limit=1&cursor={token}&q=p2-list-1"), 422)
        checked(client.get(url + f"?limit=1&cursor={token}&sort=head_seq:desc"), 422)
        checked(client.get(url + "?limit=0"), 422)
        checked(client.get(url + "?sort=updated_at:desc"), 422)

        # 版本序号排序同样稳定 keyset（head_seq 全为 0 时按 design_id 决胜），必须翻到底。
        combined, cursor = [], None
        while True:
            query = "?sort=head_seq:desc&limit=2" + (f"&cursor={cursor}" if cursor else "")
            page = checked(client.get(url + query))
            combined.extend(page["items"])
            if not page["has_more"]:
                break
            cursor = page["next_cursor"]
        assert {item["design_key"] for item in combined} == expected
        keys_order = [(item["head_seq"], item["design_id"]) for item in combined]
        assert keys_order == sorted(keys_order, reverse=True)

        # 归档后默认视图少一条；status=all 仍能读到全部。
        target = next(item for item in items if item["design_key"] in keys)
        detail = client.get(url + "/" + target["design_id"])
        checked(client.patch(url + "/" + target["design_id"], json={"schema": 1, "status": "archived"},
                             headers={"If-Match": detail.headers["ETag"]}))
        assert checked(client.get(url))["count"] == total - 1
        assert [item["design_key"] for item in checked(client.get(url + "?status=archived"))["items"]] == [
            target["design_key"]]
        assert checked(client.get(url + "?status=all"))["count"] == total

        # 旧契约仍在同一 URL 上服务：不带 IDE Accept 拿回 legacy 列表。
        legacy = client.get(url + "?limit=50", headers={"Accept": "application/json"})
        assert legacy.status_code == 200 and "total" in legacy.json()


def test_design_template_catalog_matches_create_contract(storage):
    scope, _, _, _ = create(storage)
    with client_for(storage, scope) as (client, _, _):
        catalog = checked(client.get(templates_url(scope)))
        assert [item["template"] for item in catalog["items"]] == list(APPROVED_TEMPLATES)
        for item in catalog["items"]:
            assert item["ports"] and item["clocks"] and item["source_files"]
            assert item["spec_checksum"].startswith("sha256:")
            assert all("examples/" not in path and not path.startswith("/") for path in item["source_files"])
        # 该路径没有旧契约：不带 IDE Accept 必须 406，不得静默降级。
        assert client.get(templates_url(scope), headers={"Accept": "application/json"}).status_code == 406
        # 目录 ID 可直接用于创建，且回执的 template_source 与目录同源。
        created = checked(client.post(designs_url(scope), json={
            "schema": 1, "design_key": "p2-from-catalog", "mode": "template", "template": "apb",
        }, headers={"Idempotency-Key": "p2-tpl-1"}), 201)
        assert created["top_module"] == "apb"
        assert created["metadata"]["template_source"] == "registry:apb:legacy"


def test_design_list_is_fail_closed_without_cursor_key(storage):
    scope, _, _, _ = create(storage)
    with client_for(storage, scope, cursor_key=None) as (client, _, _):
        response = client.get(designs_url(scope))
        assert response.status_code == 500 and response.json()["code"] == "CONFIGURATION_ERROR"
        # 模板目录不依赖游标密钥，仍可用。
        assert checked(client.get(templates_url(scope)))["items"]


def test_revision_history_is_keyset_paged_and_cursor_bound(storage):
    scope, design, _, service = create(storage)
    adopt(service, scope, design)
    url = base(scope, design)
    with client_for(storage, scope) as (client, _, _):
        payload = commit_payload(client, url)
        ids = [checked(client.post(url + "/revisions", json={**payload, "message": f"history-{index}"},
                                    headers={"Idempotency-Key": f"history-{index}"}), 201)["revision"]["revision_id"]
               for index in range(3)]

        page = checked(client.get(url + "/revisions"))
        assert page["count"] == 3 and not page["has_more"] and page["next_cursor"] is None
        assert [item["seq"] for item in page["items"]] == [3, 2, 1]
        assert [item["revision_id"] for item in page["items"]] == list(reversed(ids))
        # 列表只投影账本行：不读 manifest，因此不含 source/structure 正文。
        assert "source" not in page["items"][0] and "structure" not in page["items"][0]
        assert page["items"][0]["manifest_identity_required"] is True
        assert page["items"][0]["top_module"] == design.top_module
        assert page["items"][0]["file_count"] == 1
        # 与单读同口径：head 必须出现在历史里。
        assert checked(client.get(url))["head_revision_id"] == ids[-1]

        first = checked(client.get(url + "/revisions?limit=2"))
        assert [item["seq"] for item in first["items"]] == [3, 2] and first["has_more"]
        second = checked(client.get(url + "/revisions?limit=2&cursor=" + first["next_cursor"]))
        assert [item["seq"] for item in second["items"]] == [1]
        assert not second["has_more"] and second["next_cursor"] is None and second["count"] == 3
        # limit 已到存储上限时无法探测下一页，满页不能被当成「还有更多」。
        assert checked(client.get(url + "/revisions?limit=200"))["has_more"] is False

        # 游标绑定 scope/主体/设计/排序：换设计、篡改或越界 limit 都必须重新查询。
        other = create_empty(client, scope, 90)
        other_url = f"{designs_url(scope)}/{other['design_id']}"
        assert client.get(other_url + "/revisions?cursor=" + first["next_cursor"]).status_code == 422
        assert client.get(url + "/revisions?cursor=" + first["next_cursor"] + "A").status_code == 422
        assert client.get(url + "/revisions?limit=0").status_code == 422
        assert client.get(url + "/revisions?limit=201").status_code == 422
        # 旧契约仍在同一 URL 上服务：不带 IDE Accept 拿回 legacy 历史。
        legacy = client.get(url + "/revisions", headers={"Accept": "application/json"})
        assert legacy.status_code == 200 and "total" in legacy.json()


def test_revision_history_is_fail_closed_without_cursor_key(storage):
    scope, design, _, service = create(storage)
    adopt(service, scope, design)
    url = base(scope, design)
    with client_for(storage, scope, cursor_key=None) as (client, _, _):
        response = client.get(url + "/revisions")
        assert response.status_code == 500 and response.json()["code"] == "CONFIGURATION_ERROR"
        # 单读不依赖游标密钥，仍可用。
        assert "source_version" in checked(client.get(url + "/draft"))
