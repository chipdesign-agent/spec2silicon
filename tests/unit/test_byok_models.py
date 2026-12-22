"""模型边界验收：仅使用合成凭据与回环 HTTPS，无外部厂商或内网请求。"""
from __future__ import annotations

import ast
import json
import ssl
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from starlette.requests import Request

from app.agent.model_protocols import ProtocolClient
from app.api.v3.deps import Identity, get_context, get_identity
from app.api.v3.model_connections import register_model_connection_routes, requested_model
from app.errors import AccessDeniedError, ChipDesignError, ConflictError, InvalidRequestError, LLMUnavailableError, ResourceNotFoundError
from app.security.auth_mode import AuthMode
from app.security.identity import Principal, PrincipalKind, RoleBinding
from app.security.scope import ResourceScope, Role
from app.security.session import MemorySessionStore, SessionService
from app.settings.connections import ModelSnapshot
from app.settings.model_execution import ModelExecutionService, ModelSelection
from app.settings.model_policy import ModelCatalog, ModelTarget, ProjectModelPolicy

_KEYS = ("fixture-secret-alpha-1", "fixture-secret-beta-2")


@pytest.fixture
def tls_provider(tmp_path: Path) -> Iterator[tuple[str, Path, list]]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    now = datetime.now(UTC)
    cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(minutes=2))
            .not_valid_after(now + timedelta(hours=1))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), critical=False)
            .sign(key, hashes.SHA256()))
    bundle, private = tmp_path / "cert.pem", tmp_path / "key.pem"
    bundle.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    private.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                          serialization.NoEncryption()))
    observed = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            return

        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            auth = (self.headers.get("authorization"), self.headers.get("x-api-key"), self.headers.get("x-goog-api-key"))
            observed.append((self.path, self.headers.get("host"), self.headers.get("anthropic-version"), auth, data))
            if self.path.startswith("/slow/"):
                self.send_response(200)
                self.send_header("Content-Length", "100")
                self.end_headers()
                try:
                    for _ in range(100):
                        self.wfile.write(b"x")
                        time.sleep(0.03)
                except OSError:
                    return
                return
            if self.path.startswith("/reject/"):
                self.send_response(401)
                response = {"error": _KEYS[0]}
            else:
                self.send_response(200)
                if self.path == "/anthropic/v1/messages":
                    response = {"content": [{"type": "text", "text": "OK"}], "stop_reason": "end_turn", "usage": {"input_tokens": 3}}
                elif self.path == "/gemini/v1beta/models/fixture:generateContent":
                    response = {"candidates": [{"content": {"parts": [{"text": "OK"}]}, "finishReason": "STOP"}],
                                "usageMetadata": {"promptTokenCount": 3}}
                else:
                    response = {"choices": [{"message": {"content": "OK"}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 3}}
            body = json.dumps(response).encode()
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(bundle, private)
        server.socket = tls.wrap_socket(server.socket, server_side=True)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"https://localhost:{server.server_port}", bundle, observed
        finally:
            server.shutdown()
            thread.join()


@pytest.mark.parametrize(("protocol", "base", "path", "auth_header"), [
    ("openai", "/openai/v1", "/chat/completions", 0),
    ("anthropic", "/anthropic/v1", "/messages", 1),
    ("gemini", "/gemini/v1beta", "/models/fixture:generateContent", 2),
])
def test_native_protocol_round_trip_over_verified_https(tls_provider, protocol, base, path, auth_header):
    origin, ca, received = tls_provider
    target = ModelTarget(target_id="fixture", protocol=protocol, base_url=origin + base, models=("fixture",), ca_bundle=str(ca))
    catalog = ModelCatalog([target], {}, test_loopback=True)

    def generate(secret: str) -> tuple[str, dict]:
        client = ProtocolClient(catalog, catalog.get("fixture"), "fixture", secret, max_tokens=64)
        return client.generate(prompt="Check the fixture"), client.last_usage

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(generate, _KEYS)) == [("OK", {"prompt_tokens": 3})] * 2
    assert len(received) == 2
    assert {entry[3][auth_header] for entry in received} == {f"Bearer {key}" if protocol == "openai" else key for key in _KEYS}
    for request_path, host, version, headers, data in received:
        assert request_path == base + path and host == origin.removeprefix("https://")
        assert version == ("2023-06-01" if protocol == "anthropic" else None)
        assert sum(value is not None for value in headers) == 1
        assert all(key not in request_path and key not in json.dumps(data) for key in _KEYS)
        if protocol == "gemini":
            assert data["generationConfig"] == {"maxOutputTokens": 64}
        else:
            assert data["model"] == "fixture" and data["max_tokens"] == 64


def test_upstream_failure_is_classified_without_body_and_ca_changes_digest(tls_provider):
    origin, ca, _ = tls_provider
    target = ModelTarget(target_id="fixture", protocol="openai", base_url=origin + "/reject/v1",
                         models=("fixture",), ca_bundle=str(ca))
    catalog = ModelCatalog([target], {}, test_loopback=True)
    with pytest.raises(LLMUnavailableError) as caught:
        ProtocolClient(catalog, catalog.get("fixture"), "fixture", _KEYS[0]).generate(prompt="fixture")
    assert caught.value.context["reason"] == "MODEL_CREDENTIAL_INVALID"
    assert _KEYS[0] not in str(caught.value) and _KEYS[0] not in str(caught.value.public_dict())
    ca.write_bytes(ca.read_bytes() + b"\n")
    changed = ModelCatalog([target], {}, test_loopback=True)
    assert catalog.get("fixture").digest != changed.get("fixture").digest


def test_https_total_deadline_interrupts_a_trickling_response(tls_provider):
    origin, ca, _ = tls_provider
    target = ModelTarget(target_id="fixture", protocol="openai", base_url=origin + "/slow/v1",
                         models=("fixture",), ca_bundle=str(ca))
    catalog = ModelCatalog([target], {}, test_loopback=True)
    start = time.monotonic()
    with pytest.raises(LLMUnavailableError) as caught:
        ProtocolClient(catalog, catalog.get("fixture"), "fixture", _KEYS[0], timeout=0.4).generate(prompt="fixture")
    assert caught.value.context["reason"] == "MODEL_TIMEOUT"
    assert time.monotonic() - start < 2.0


def test_personal_default_never_falls_back_and_delegation_rechecks():
    target = ModelTarget(target_id="fixture", protocol="openai", base_url="https://provider.example/v1", models=("fixture",))
    policy = ProjectModelPolicy(personal_targets={"fixture"}, organization_providers={"corp"}, data_categories={"design"})
    catalog = ModelCatalog([target], {"acme/chip": policy})
    target = catalog.get("fixture")
    selected = ModelSnapshot("personal", "a" * 32, 1, target, "fixture", _KEYS[0])
    scope = ResourceScope.workspace_scope("acme", "chip", "main", "user:alice")
    alice = Principal(subject="user:alice", kind=PrincipalKind.USER)
    bob = Principal(subject="user:bob", kind=PrincipalKind.USER)
    personal = SimpleNamespace(catalog=catalog, snapshot=Mock(side_effect=ResourceNotFoundError("missing")))
    organization = Mock()
    factory = Mock()
    factory.return_value.generate.return_value = "OK"
    service = ModelExecutionService(personal, organization, personal_enabled=True,
                                    limits=SimpleNamespace(acquire=lambda *_: nullcontext()), client_factory=factory)
    with pytest.raises(ResourceNotFoundError):
        service.freeze(scope, bob, ModelSelection(), frozenset({"design"}))
    organization.resolve_snapshot.assert_not_called()
    personal.snapshot.side_effect = None
    personal.snapshot.return_value = selected
    frozen = service.freeze(scope, alice, ModelSelection(), frozenset({"design"}))
    assert _KEYS[0] not in repr(frozen) and _KEYS[0] not in repr(selected)
    assert personal.snapshot.call_args.kwargs["decrypt"] is False
    with pytest.raises(AccessDeniedError):
        service.bound(scope, frozen, lambda: bob)
    guarded = service.bound(scope, frozen, lambda: alice)
    assert guarded.generate(prompt="fixture") == "OK"
    assert factory.call_count == 1
    personal.snapshot.return_value = replace(selected, revision=2)
    with pytest.raises(ConflictError, match="已改变"):
        guarded.generate(prompt="fixture")
    assert factory.call_count == 1
    catalog.projects["acme/chip"] = ProjectModelPolicy()
    with pytest.raises(ConflictError, match="策略已改变"):
        guarded.generate(prompt="fixture")
    assert factory.call_count == 1


def test_selection_contract_rejects_extra_fields_and_duplicate_headers():
    def request(*values: bytes) -> Request:
        return Request({"type": "http", "headers": [(b"x-cda-model-selection", value) for value in values]})

    assert requested_model(request()).source == "personal_default"
    choice = b'{"source":"organization","connection_id":"corp"}'
    assert requested_model(request(choice)) == ModelSelection(source="organization", connection_id="corp")
    with pytest.raises(InvalidRequestError):
        requested_model(request(choice, choice))
    with pytest.raises(InvalidRequestError):
        requested_model(request(b'{"source":"organization","connection_id":"corp","owner":"user:alice"}'))


def test_personal_api_uses_cookie_subject_and_csrf_for_cross_account_operations():
    app = FastAPI()
    sessions = SessionService(MemorySessionStore())
    cid = "a" * 32
    case = {"subject": "user:bob"}

    def identity():
        principal = Principal(subject=case["subject"], kind=PrincipalKind.USER,
                              bindings=(RoleBinding(scope=ResourceScope.tenant_scope("acme"), role=Role.DEVELOPER),))
        if principal.subject not in issued:
            issued[principal.subject] = sessions.issue(principal).record
        return Identity(principal=principal, session=issued[principal.subject])

    def get(tenant, owner, connection):
        if (tenant, owner, connection) != ("acme", "user:alice", cid):
            raise ResourceNotFoundError("连接不存在")
        return {"connection_id": cid, "verified": False}

    def save(tenant, owner, _payload, *, connection_id, expected_revision):
        assert expected_revision == 1
        return get(tenant, owner, connection_id)

    def delete(tenant, owner, connection, _revision):
        get(tenant, owner, connection)

    def probe(tenant, owner, connection, _revision, **_):
        get(tenant, owner, connection)
        return {"state": "generation_verified"}

    issued = {}
    context = SimpleNamespace(settings=SimpleNamespace(auth_mode=AuthMode.LOCAL), sessions=sessions,
        models=SimpleNamespace(personal=SimpleNamespace(get=get, save=save, delete=delete),
                               require_enabled=lambda: None, probe=probe))
    app.dependency_overrides[get_context] = lambda: context
    app.dependency_overrides[get_identity] = identity
    register_model_connection_routes(app)

    @app.exception_handler(ChipDesignError)
    async def safe_error(_request, error):
        return JSONResponse(error.public_dict(), status_code=error.http_status)

    route = f"/api/v3/settings/acme/model-connections/{cid}"
    body = {"display_name": "Example", "target_id": "fixture", "model": "allowed"}
    with TestClient(app) as client:
        assert client.get(route).status_code == 404
        assert client.patch(route, json=body, headers={"If-Match": "1"}).status_code == 401
        headers = {"If-Match": "1", "X-CSRF-Token": issued["user:bob"].csrf_token}
        assert client.patch(route, json=body, headers=headers).status_code == 404
        assert client.delete(route, headers=headers).status_code == 404
        assert client.post(route + "/tests", json={"kind": "generation"}, headers=headers).status_code == 404
        case["subject"] = "user:alice"
        assert client.get(route).json() == {"connection_id": cid, "verified": False}
        assert client.patch(route, json=body, headers=headers).status_code == 401
        headers["X-CSRF-Token"] = issued["user:alice"].csrf_token
        assert client.patch(route, json=body, headers=headers).status_code == 200


@pytest.mark.parametrize("module", ["canvas", "run_advice", "designs", "ide_designs", "physical_risk",
                                    "ide_workflows", "implementation", "orfs_experiments", "app"])
def test_enterprise_routes_do_not_construct_environment_model_clients(module):
    source = Path(__file__).resolve().parents[2] / "app" / "api" / "v3" / f"{module}.py"
    tree = ast.parse(source.read_bytes())
    forbidden = {"build_llm", "resolve_debug_model", "resolve_llm_config", "physical_model_env"}
    imports = {item.name for node in ast.walk(tree) if isinstance(node, (ast.Import, ast.ImportFrom)) for item in node.names}
    assert not (imports & forbidden)
