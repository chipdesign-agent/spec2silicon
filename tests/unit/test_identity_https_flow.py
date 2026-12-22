"""真实本机 HTTPS 测试 IdP 往返；不是企业 IdP 验收证据。"""

from __future__ import annotations

import base64
import hashlib
import json
import ssl
import threading
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlsplit

import jwt
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from app.errors import AuthenticationError, ConflictError
from app.persistence.identity_directory import MemoryIdentityRepository
from app.security.authorization import AuthorizationService
from app.security.identity_config_service import IdentityConfigService
from app.security.identity_models import OidcDraft
from app.security.identity_service import IdentityService
from app.security.oidc_network import OidcNetwork
from app.security.session import MemorySessionStore, SessionService
from app.settings.crypto import SecretBox


@pytest.fixture
def https_idp(tmp_path):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    now = datetime.now(UTC)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    certificate = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
                   .serial_number(x509.random_serial_number()).not_valid_before(now-timedelta(minutes=1)).not_valid_after(now+timedelta(days=1))
                   .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), critical=False)
                   .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True).sign(key, hashes.SHA256()))
    cert = tmp_path / "test-ca.pem"
    cert.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    private = tmp_path / "test-key.pem"
    private.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    grants = {}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            return None

        def reply(self, value):
            payload = json.dumps(value).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self):
            uri = urlsplit(self.path)
            if uri.path.endswith("openid-configuration"):
                self.reply({"issuer": issuer, "authorization_endpoint": issuer+"/authorize", "token_endpoint": issuer+"/token", "jwks_uri": issuer+"/keys", "id_token_signing_alg_values_supported": ["RS256"]})
            elif uri.path == "/keys":
                jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
                self.reply({"keys": [jwk | {"kid": "test-key", "use": "sig", "alg": "RS256"}]})
            elif uri.path == "/authorize":
                query = parse_qs(uri.query)
                code = hashlib.sha256(self.path.encode()).hexdigest()
                grants[code] = query
                self.reply({"code": code, "state": query["state"][0]})
            else:
                self.send_error(404)

        def do_POST(self):
            form = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
            query = grants.pop(form["code"][0])
            actual = base64.urlsafe_b64encode(hashlib.sha256(form["code_verifier"][0].encode()).digest()).rstrip(b"=").decode()
            if actual != query["code_challenge"][0]:
                self.send_error(401)
                return
            moment = int(datetime.now(UTC).timestamp())
            self.reply({"id_token": jwt.encode({"iss": issuer, "aud": "chipdesign", "sub": "local-admin", "iat": moment,
                                               "exp": moment+300, "nonce": query["nonce"][0], "groups": ["engineers"]},
                                              key, algorithm="RS256", headers={"kid": "test-key"})})

    server = HTTPServer(("127.0.0.1", 0), Handler)
    issuer = "https://localhost:" + str(server.server_port)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, private)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    network = OidcNetwork({"CDA_AUTH_MODE": "local_token", "CDA_OIDC_ALLOWED_HOSTS": "localhost", "CDA_OIDC_CA_BUNDLE": str(cert)})
    # localhost 的首地址可能为 ::1；固定夹具解析到 IPv4，而不绕过 IP 或 TLS 校验。
    original = network.addresses
    network.addresses = lambda url: (original(url)[0], [item for item in original(url)[1] if item[0] == 2])
    try:
        yield issuer, network
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_full_login_test_does_not_replace_admin_session(https_idp):
    issuer, network = https_idp

    class Directory:
        def bindings_for(self, _subject):
            return ()

    service = IdentityService(MemoryIdentityRepository(), AuthorizationService(Directory()), SessionService(MemorySessionStore()))
    user = service.bootstrap("operator", "A-long-test-password-123")
    issued = service.local_login("operator", "A-long-test-password-123", "127.0.0.1")
    config = IdentityConfigService(service, SecretBox(b"a"*32), network, public_base_url="https://chipdesign.test")
    version = config.save(user.subject, OidcDraft(issuer=issuer, client_id="chipdesign", token_auth_method="none", secret_action="clear"), 1)
    connection = config.connection_test(user.subject, issued.record.token_hash, version.version, "connection-one")
    assert connection["state"] == "passed"
    authorization, operation = config.begin(actor=user.subject, session_hash=issued.record.token_hash, version_id=version.version, operation_id="login-operation")
    response = network.get_json(authorization.url, timeout=10)
    result, metadata = config.complete(response["state"], response["code"], test=True, session_hash=issued.record.token_hash)
    assert result.claims.sub == "local-admin" and metadata["purpose"] == "test"
    with service.repository.transaction() as tx:
        assert tx.get("operations", operation)["state"] == "passed"
        assert len(tx.rows("users")) == 1
        assert tx.rows("external") == []
        assert authorization.state not in json.dumps(tx.records)
    assert service.resolve(issued.token)[0].subject == user.subject
    activated = config.transition(user.subject, issued.record.token_hash, "activate", 2, version=version.version, key="activate-one")
    assert activated["active_version"] == version.version
    # 原样重试回放回执，不先比较已经推进的 policy_revision。
    assert config.transition(user.subject, issued.record.token_hash, "activate", 2, version=version.version, key="activate-one") == activated
    with pytest.raises(AuthenticationError):
        config.complete(response["state"], response["code"], test=True, session_hash=issued.record.token_hash)
    assert service.resolve(issued.token)[0].subject == user.subject


def test_network_rejects_unregistered_private_or_metadata_target():
    network = OidcNetwork({})
    for url in ("https://169.254.169.254/latest", "https://127.0.0.1/", "http://idp.test"):
        with pytest.raises(AuthenticationError):
            network.addresses(url)
