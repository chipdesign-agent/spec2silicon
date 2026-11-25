"""LLM 端点出站策略：https、私网/元数据拦截、白名单、DNS 复核与响应上限。

全部不联网：字面量 IP 与注入的解析器足以覆盖判定分支。
"""

from __future__ import annotations

import urllib.request

import pytest

from app.agent.llm_transport import Endpoint, HttpChatClient, _NoRedirectHandler
from app.errors import ConfigurationError, EndpointDeniedError, LLMUnavailableError
from app.security.llm_endpoint import EndpointPolicy

DEFAULT = EndpointPolicy()


def _parsed(policy: EndpointPolicy, url: str):
    return policy.check_url(url)


def test_metadata_and_reserved_addresses_are_always_denied() -> None:
    for url in (
        "https://169.254.169.254/v1",
        "https://100.100.100.200/v1",
        "https://0.0.0.0/v1",
        "https://224.0.0.1/v1",
        "https://[fd00:ec2::254]/v1",
        "https://[fe80::1]/v1",
    ):
        with pytest.raises(EndpointDeniedError):
            _parsed(DEFAULT, url)
    # 显式允许私网也不能放行元数据
    with pytest.raises(EndpointDeniedError):
        _parsed(EndpointPolicy(allow_private=True), "https://169.254.169.254/v1")


def test_private_endpoints_require_explicit_opt_in() -> None:
    with pytest.raises(EndpointDeniedError) as excinfo:
        _parsed(DEFAULT, "https://10.1.2.3/v1")
    assert excinfo.value.context["denial"] == "private"
    assert "LLM_ALLOW_PRIVATE_ENDPOINTS" in excinfo.value.message

    parsed = _parsed(EndpointPolicy(allow_private=True), "https://10.1.2.3/v1")
    assert parsed.host == "10.1.2.3"


def test_plain_http_is_loopback_only() -> None:
    assert _parsed(DEFAULT, "http://127.0.0.1:8000/v1").scheme == "http"
    assert _parsed(DEFAULT, "http://localhost:8000/v1").is_loopback_name
    with pytest.raises(EndpointDeniedError, match="回环"):
        _parsed(DEFAULT, "http://api.example.com/v1")
    # 私网明文同样拒绝：即使显式允许私网，也不让 key 明文上网
    with pytest.raises(EndpointDeniedError, match="回环"):
        _parsed(EndpointPolicy(allow_private=True), "http://10.1.2.3/v1")


def test_userinfo_is_rejected() -> None:
    with pytest.raises(EndpointDeniedError) as excinfo:
        _parsed(DEFAULT, "https://user:pass@api.example.com/v1")
    assert excinfo.value.context["denial"] == "userinfo"


def test_host_allowlist_is_exclusive() -> None:
    policy = EndpointPolicy(allowed_hosts=("api.example.com",))
    assert _parsed(policy, "https://API.example.com/v1").host == "api.example.com"
    with pytest.raises(EndpointDeniedError) as excinfo:
        _parsed(policy, "https://evil.example.net/v1")
    assert excinfo.value.context["denial"] == "host_not_allowed"


def test_policy_from_env_parses_flags_hosts_and_limit() -> None:
    policy = EndpointPolicy.from_env(
        {
            "LLM_ALLOW_PRIVATE_ENDPOINTS": "yes",
            "LLM_ALLOWED_HOSTS": " A.example.com , b.example.com ",
            "LLM_MAX_RESPONSE_BYTES": "2048",
        }
    )
    assert policy.allow_private is True
    assert policy.allowed_hosts == ("a.example.com", "b.example.com")
    assert policy.max_response_bytes == 2048
    assert EndpointPolicy.from_env({}) == DEFAULT
    assert EndpointPolicy.from_env({"LLM_ALLOW_PRIVATE_ENDPOINTS": "off"}).allow_private is False


@pytest.mark.parametrize(
    ("env", "message"),
    [
        ({"LLM_ALLOW_PRIVATE_ENDPOINTS": "maybe"}, "LLM_ALLOW_PRIVATE_ENDPOINTS"),
        ({"LLM_MAX_RESPONSE_BYTES": "lots"}, "LLM_MAX_RESPONSE_BYTES"),
        ({"LLM_MAX_RESPONSE_BYTES": "10"}, "1024"),
    ],
)
def test_policy_from_env_rejects_bad_values(env: dict[str, str], message: str) -> None:
    with pytest.raises(ConfigurationError, match=message):
        EndpointPolicy.from_env(env)


def test_resolved_addresses_are_classified() -> None:
    with pytest.raises(EndpointDeniedError) as denied:
        DEFAULT.check_resolved("models.example.com", ("169.254.169.254",))
    assert denied.value.context["denial"] == "metadata"
    with pytest.raises(EndpointDeniedError, match="重绑定"):
        DEFAULT.check_resolved("models.example.com", ("127.0.0.1",))
    with pytest.raises(EndpointDeniedError) as private:
        DEFAULT.check_resolved("models.example.com", ("192.168.1.10",))
    assert private.value.context["denial"] == "private"
    with pytest.raises(EndpointDeniedError) as unresolved:
        DEFAULT.check_resolved("models.example.com", ())
    assert unresolved.value.context["denial"] == "unresolved"
    EndpointPolicy(allow_private=True).check_resolved("models.example.com", ("192.168.1.10",))


def test_endpoint_maps_denial_to_configuration_error() -> None:
    with pytest.raises(ConfigurationError) as excinfo:
        Endpoint(base_url="https://10.0.0.5/v1", api_key="k", model="m")
    assert "私网" in excinfo.value.message
    endpoint = Endpoint(
        base_url="https://10.0.0.5/v1",
        api_key="k",
        model="m",
        policy=EndpointPolicy(allow_private=True),
    )
    assert endpoint.parsed.host == "10.0.0.5"


def _endpoint(url: str, policy: EndpointPolicy = DEFAULT) -> Endpoint:
    return Endpoint(base_url=url, api_key="k", model="m", timeout_s=5.0, policy=policy)


def test_dns_rebinding_is_blocked_before_any_request() -> None:
    client = HttpChatClient(_endpoint("https://models.example.com/v1"), resolver=lambda _: ("10.1.2.3",))
    with pytest.raises(LLMUnavailableError) as excinfo:
        client.generate(prompt="x")
    assert excinfo.value.context["denial"] == "private"

    unresolvable = HttpChatClient(
        _endpoint("https://models.example.com/v1"), resolver=lambda _: ()
    )
    with pytest.raises(LLMUnavailableError, match="无法解析"):
        unresolvable.generate(prompt="x")


def test_response_body_over_limit_fails_instead_of_truncating(llm_stub) -> None:  # noqa: ANN001
    llm_stub.reply_text = "x" * 4000
    client = HttpChatClient(
        _endpoint(llm_stub.base_url, EndpointPolicy(max_response_bytes=1024))
    )
    with pytest.raises(LLMUnavailableError, match="响应体超过上限") as excinfo:
        client.generate(prompt="x")
    assert excinfo.value.context["limit"] == 1024


def test_redirects_are_not_followed() -> None:
    request = urllib.request.Request("https://api.example.com/v1/chat/completions")
    with pytest.raises(LLMUnavailableError, match="重定向") as excinfo:
        _NoRedirectHandler().redirect_request(
            request, None, 302, "Found", {}, "https://169.254.169.254/latest"
        )
    assert excinfo.value.context["status"] == 302
