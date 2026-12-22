"""通过真实会话/CSRF 依赖测试实例身份 API，不调用企业 IdP。"""

import pytest
from fastapi import Depends, FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.api.v3.auth import register_auth_routes
from app.api.v3.config import EnterpriseSettings
from app.api.v3.deps import CONTEXT_ATTR, EnterpriseContext, get_identity
from app.api.v3.identity_admin import register_identity_routes
from app.api.v3.local_auth import register_local_login_routes
from app.errors import ChipDesignError
from app.persistence.identity_directory import MemoryIdentityRepository
from app.security.auth_mode import AuthMode
from app.security.authorization import AuthorizationService
from app.security.identity_config_service import IdentityConfigService
from app.security.identity_service import IdentityService
from app.security.password_codec import password_hash
from app.security.session import MemorySessionStore, SessionService
from app.settings.crypto import SecretBox


class Directory:
    def bindings_for(self, _subject):
        return ()


class Network:
    fingerprint = "api-fixture"


@pytest.fixture
def api():
    directory = Directory()
    sessions = SessionService(MemorySessionStore())
    authz = AuthorizationService(directory)
    service = IdentityService(MemoryIdentityRepository(), authz, sessions,
                              env={"CDA_RECOVERY_USERNAME": "recover", "CDA_RECOVERY_PASSWORD_HASH": password_hash("Recovery-test-password-123")})
    user = service.bootstrap("operator", "A-long-test-password-123")
    issued = service.local_login("operator", "A-long-test-password-123", "127.0.0.1")
    configuration = IdentityConfigService(service, SecretBox(b"a"*32), Network(), public_base_url="https://chipdesign.test")
    context = EnterpriseContext(settings=EnterpriseSettings(auth_mode=AuthMode.OIDC), database=None, directory=directory,
                                spaces=None, sessions=sessions, authz=authz, tokens=None, artifacts=None, legacy=None,
                                oidc=None, local_tokens=None, identities=service, identity_config=configuration)
    app = FastAPI()
    setattr(app.state, CONTEXT_ATTR, context)
    register_local_login_routes(app)
    register_auth_routes(app)
    register_identity_routes(app)
    @app.exception_handler(ChipDesignError)
    async def errors(_request, exc):
        return JSONResponse(status_code=exc.http_status, content=exc.public_dict())
    @app.get("/api/v3/business")
    def business(identity=Depends(get_identity)):
        return {"subject": identity.principal.subject}
    client = TestClient(app, base_url="https://chipdesign.test", client=("127.0.0.1", 12345))
    client.cookies.set("cda_session", issued.token, path="/api/v3")
    yield client, service, user, issued
    client.close()


def test_config_is_instance_scoped_and_secret_is_not_echoed(api):
    client, _, _, issued = api
    headers = {"X-CSRF-Token": issued.csrf_token, "If-Match": "1"}
    response = client.post("/api/v3/settings/identity/oidc/versions", json={"issuer": "https://idp.test", "client_id": "chipdesign", "secret_action": "replace", "client_secret": "fixture-client-secret"}, headers=headers)
    assert response.status_code == 200 and "fixture-client-secret" not in response.text
    config = client.get("/api/v3/settings/identity/config").json()
    assert config["active"] is None and config["draft"]["version"] == response.json()["version"]
    assert config["policy"]["policy_revision"] == 2


def test_cookie_write_requires_csrf(api):
    client, _, _, _ = api
    response = client.post("/api/v3/settings/identity/oidc/versions", json={"issuer": "https://idp.test", "client_id": "chipdesign"}, headers={"If-Match": "1"})
    assert response.status_code == 401


def test_activation_without_matching_tests_is_rejected(api):
    client, _, _, issued = api
    headers = {"X-CSRF-Token": issued.csrf_token, "If-Match": "1"}
    version = client.post("/api/v3/settings/identity/oidc/versions", json={"issuer": "https://idp.test", "client_id": "chipdesign", "token_auth_method": "none"}, headers=headers).json()["version"]
    response = client.post("/api/v3/settings/identity/oidc/activate", json={"expected_revision": 2, "version": version}, headers={"X-CSRF-Token": issued.csrf_token, "If-Match": "2", "Idempotency-Key": "activation-test"})
    assert response.status_code == 409


def test_recovery_session_cannot_access_engineering(api):
    client, _, _, _ = api
    response = client.post("/api/v3/auth/recovery/login", json={"username": "recover", "password": "Recovery-test-password-123"})
    assert response.status_code == 200
    assert client.get("/api/v3/business").status_code == 401
    assert client.get("/api/v3/settings/identity/config").status_code == 200
    assert client.get("/api/v3/settings/identity/users").status_code == 401


def test_cross_origin_local_login_is_rejected(api):
    client, _, _, _ = api
    response = client.post("/api/v3/auth/local/login", json={"username": "operator", "password": "A-long-test-password-123"}, headers={"Origin": "https://attacker.test"})
    assert response.status_code == 422


def test_normal_user_cannot_manage_instance(api):
    client, service, admin, _ = api
    user = service.create_user(admin.subject, "member", "A-long-test-password-123")
    session = service.local_login("member", "A-long-test-password-123", "127.0.0.2")
    service.change_password(session.record.token_hash, "A-long-test-password-123", "A-new-long-password-123")
    issued = service.local_login("member", "A-new-long-password-123", "127.0.0.2")
    client.cookies.set("cda_session", issued.token, path="/api/v3")
    assert client.get("/api/v3/settings/identity/config").status_code == 403
    assert not user.is_instance_admin
