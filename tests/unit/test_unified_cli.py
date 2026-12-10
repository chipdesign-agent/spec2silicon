"""受管提交命令只调用显式绑定的工作区 API。"""

from __future__ import annotations

import json
from types import SimpleNamespace

import httpx
import pytest

from app.workflow.unified import cli

API = "https://scratch.invalid"
TOKEN = "fixture-service-token"
DESIGN = "a" * 32
REVISION = "b" * 32
ARGV = [
    "--api-url", API, "--tenant", "org", "--project", "prj", "--workspace", "ws",
    "--design-id", DESIGN, "--revision-id", REVISION, "--profile", "managed-simulation",
    "--profile-version", "1", "--idempotency-key", "build:17",
]


def _wire(monkeypatch: pytest.MonkeyPatch, handler: object) -> None:
    client_class = httpx.Client

    def client(**kwargs: object) -> httpx.Client:
        assert kwargs["trust_env"] is False
        return client_class(transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(cli, "httpx", SimpleNamespace(
        Client=client, URL=httpx.URL, InvalidURL=httpx.InvalidURL, RequestError=httpx.RequestError,
    ))


@pytest.mark.parametrize("status", [200, 202])
def test_success_is_submission_not_simulation(
    status: int, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    calls = []

    def reply(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(status, json={})

    def validated(content: bytes) -> SimpleNamespace:
        assert content == b"{}"
        return SimpleNamespace(created=status == 202, run=SimpleNamespace(
            scope=SimpleNamespace(tenant="org", project="prj", workspace="ws"), design_id=DESIGN,
            design_revision_id=REVISION, workflow_id="managed-simulation", workflow_version=1, run_id="1" * 32,
            state="QUEUED",
        ))

    _wire(monkeypatch, reply)
    monkeypatch.setenv(cli.TOKEN_ENV, TOKEN)
    monkeypatch.setattr(cli.RunCreateView, "model_validate_json", validated)
    assert cli.main(ARGV) == 0
    request, = calls
    assert request.method == "POST" and request.url == f"{API}/api/v3/workspaces/org/prj/ws/designs/{DESIGN}/runs"
    assert request.headers["Authorization"] == f"Bearer {TOKEN}"
    assert request.headers["Idempotency-Key"] == "build:17"
    assert json.loads(request.content) == dict(
        design_revision_id=REVISION, profile="managed-simulation", profile_version=1, accept_clamp=False,
    )
    captured = capsys.readouterr()
    assert json.loads(captured.out) == {
        "run_id": "1" * 32, "design_revision_id": REVISION, "state": "QUEUED", "created": status == 202,
    }
    assert not captured.err


@pytest.mark.parametrize(("status", "code"), [(307, "SUBMIT_REJECTED"), (409, "DESIGN_BINDING_REQUIRED"),
                                              (202, "INVALID_SUBMIT_RESPONSE"), (None, "SUBMIT_UNCONFIRMED")])
def test_failures_do_not_retry_redirect_or_echo_response(
    status: int | None, code: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    calls = []

    def reply(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if status is None:
            raise httpx.ReadTimeout(TOKEN, request=request)
        body = {"message": TOKEN}
        if status == 409:
            body["code"] = code
        return httpx.Response(status, json=body, headers={"Location": "https://other.invalid/"})

    _wire(monkeypatch, reply)
    monkeypatch.setenv(cli.TOKEN_ENV, TOKEN)
    assert cli.main(ARGV) == 1
    assert len(calls) == 1
    captured = capsys.readouterr()
    assert not captured.out and TOKEN not in captured.err
    assert json.loads(captured.err)["code"] == code


@pytest.mark.parametrize(("flag", "value", "code"), [
    ("--api-url", "http://scratch.invalid", "INVALID_API_URL"),
    ("--api-url", "https://user:sensitive@scratch.invalid", "INVALID_API_URL"),
    ("--workspace", "../other", "INVALID_SCOPE"),
    ("--revision-id", "head", "INVALID_REQUEST"),
    ("--idempotency-key", "with a space", "INVALID_REQUEST"),
])
def test_rejects_invalid_cli_coordinates_before_http(
    flag: str, value: str, code: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    _wire(monkeypatch, lambda _: pytest.fail("无效参数不应触发 HTTP 请求"))
    monkeypatch.setenv(cli.TOKEN_ENV, TOKEN)
    args = ARGV.copy()
    args[args.index(flag) + 1] = value
    assert cli.main(args) == 1
    assert json.loads(capsys.readouterr().err)["code"] == code


def test_token_and_explicit_revision_are_required(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    _wire(monkeypatch, lambda _: pytest.fail("缺少身份或绑定不应触发 HTTP 请求"))
    monkeypatch.delenv(cli.TOKEN_ENV, raising=False)
    assert cli.main(ARGV) == 1
    assert json.loads(capsys.readouterr().err)["code"] == "SERVICE_TOKEN_REQUIRED"
    start = ARGV.index("--revision-id")
    with pytest.raises(SystemExit, match="2"):
        cli.main(ARGV[:start] + ARGV[start + 2:])
