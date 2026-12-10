"""阶段 E3：执行目标 = 仿真器 Profile × 执行后端（纯逻辑，不启动工具、不联网）。

覆盖硬边界：

* 请求体只能给 ``<profile_id>@<backend>``，格式非法或不认识的组合一律 ``UNSUPPORTED``，
  不静默回落默认目标；
* 实验性 profile（questa/vcs/xcelium）只能在外部 MCP 后端上执行；
* 容器目标必须由部署方 ``CDA_DOCKER_TARGET=1`` 显式开启；
* 能力投影只列已登记 profile，``signoff`` 恒为 False，实验性 profile 默认隐藏。

这些用例不产生任何仿真结论，也没有性能或覆盖率含义。
"""

from __future__ import annotations

import pytest

from app.errors import UnsupportedToolError
from app.tools.eda.backends import (
    BACKEND_KINDS,
    DEFAULT_BACKEND,
    ENV_DOCKER_TARGET,
    ENV_MCP_ALLOW_PRIVATE,
    ENV_MCP_ALLOWED_HOSTS,
    ENV_MCP_ENDPOINT_ID,
    ENV_MCP_ENDPOINT_URI,
    ENV_MCP_SECRET_REF,
    ExecutionTarget,
    default_target,
    execution_target_views,
    mcp_bridge_config,
    parse_execution_target,
)

MCP_ENV = {
    ENV_MCP_ENDPOINT_ID: "acme-sim",
    ENV_MCP_ENDPOINT_URI: "https://bridge.example.com/simulate",
}


# --------------------------------------------------------------------------- 默认值


def test_default_target_is_verilator_local() -> None:
    target = parse_execution_target(None)
    assert target.target_id == "verilator@local_process"
    assert target.profile.profile_id == "verilator"
    assert target.profile.simulator == "verilator"
    assert target.backend == DEFAULT_BACKEND
    assert target.external is False
    assert target == default_target()


@pytest.mark.parametrize("value", [None, "", "   ", "\t\n"])
def test_blank_target_falls_back_to_default(value: str | None) -> None:
    """空值代表"客户没选"，必须与阶段 E 之前完全一致。"""
    assert parse_execution_target(value).target_id == "verilator@local_process"


def test_target_identity_changes_with_backend() -> None:
    local = parse_execution_target("verilator@local_process", env=MCP_ENV)
    remote = parse_execution_target("verilator@mcp", env=MCP_ENV)
    assert local.profile == remote.profile
    assert local.identity() != remote.identity()
    assert isinstance(local, ExecutionTarget)


# --------------------------------------------------------------------------- 本地目标


def test_both_local_profiles_are_selectable() -> None:
    assert parse_execution_target("verilator@local_process").profile.simulator == "verilator"
    assert parse_execution_target("icarus@local_process").profile.simulator == "icarus"


@pytest.mark.parametrize(
    "value",
    [
        "verilator",  # 缺 backend
        "verilator@",  # 空 backend
        "@local_process",  # 空 profile
        "Verilator@local_process",  # profile 必须小写
        "verilator@LOCAL_PROCESS",  # backend 必须小写
        "verilator@local-process",  # backend 用下划线
        "verilator@local_process@mcp",  # 多个 @
        "verilator @local_process",
        "../../etc@local_process",
    ],
)
def test_malformed_target_is_rejected(value: str) -> None:
    with pytest.raises(UnsupportedToolError) as excinfo:
        parse_execution_target(value)
    assert excinfo.value.code == "UNSUPPORTED"
    assert excinfo.value.context.get("execution_target") == value.strip()


@pytest.mark.parametrize("backend", ["kubernetes", "ssh", "grpc", "cloud"])
def test_unknown_backend_is_rejected(backend: str) -> None:
    with pytest.raises(UnsupportedToolError) as excinfo:
        parse_execution_target(f"verilator@{backend}")
    assert "未登记的执行后端" in excinfo.value.message
    assert excinfo.value.context["backends"] == list(BACKEND_KINDS)


def test_unregistered_profile_is_rejected() -> None:
    with pytest.raises(UnsupportedToolError) as excinfo:
        parse_execution_target("nosuchsim@local_process")
    assert "未登记" in excinfo.value.message
    assert "verilator" in excinfo.value.context["known"]


# --------------------------------------------------------------------------- 实验性 profile


@pytest.mark.parametrize(
    "value", ["questa-experimental@local_process", "vcs-experimental@local_process"]
)
def test_experimental_profile_cannot_run_locally(value: str) -> None:
    """本机没有商业许可证：不能选了商业仿真器却用 verilator 悄悄跑。"""
    with pytest.raises(UnsupportedToolError) as excinfo:
        parse_execution_target(value)
    assert "实验性" in str(excinfo.value.context["reason"])


def test_experimental_profile_requires_mcp_configuration() -> None:
    with pytest.raises(UnsupportedToolError) as excinfo:
        parse_execution_target("questa-experimental@mcp")
    assert ENV_MCP_ENDPOINT_ID in str(excinfo.value.context["reason"])


@pytest.mark.parametrize(
    "profile", ["questa-experimental", "vcs-experimental", "xcelium-experimental"]
)
def test_experimental_profile_runs_on_configured_bridge(profile: str) -> None:
    target = parse_execution_target(f"{profile}@mcp", env=MCP_ENV)
    assert target.external is True
    assert target.profile.experimental is True
    assert target.target_id == f"{profile}@mcp"


def test_experimental_profile_is_hidden_by_default() -> None:
    ids = {view.target_id for view in execution_target_views(env=MCP_ENV)}
    assert "verilator@local_process" in ids
    assert not any("experimental" in target for target in ids)


def test_experimental_profile_visible_with_flag() -> None:
    views = execution_target_views(env=MCP_ENV, include_experimental=True)
    by_id = {view.target_id: view for view in views}
    questa = by_id["questa-experimental@mcp"]
    assert questa.available is True
    assert questa.experimental is True
    assert questa.signoff is False
    assert by_id["questa-experimental@local_process"].available is False


# --------------------------------------------------------------------------- 容器目标


def test_docker_target_requires_deployment_flag() -> None:
    with pytest.raises(UnsupportedToolError) as excinfo:
        parse_execution_target("verilator@docker")
    assert ENV_DOCKER_TARGET in str(excinfo.value.context["reason"])

    target = parse_execution_target("verilator@docker", env={ENV_DOCKER_TARGET: "1"})
    assert target.backend == "docker"
    assert target.external is False


def test_experimental_profile_never_uses_docker() -> None:
    with pytest.raises(UnsupportedToolError) as excinfo:
        parse_execution_target(
            "questa-experimental@docker", env={ENV_DOCKER_TARGET: "1"}
        )
    assert "实验性" in str(excinfo.value.context["reason"])


# --------------------------------------------------------------------------- MCP 配置


def test_bridge_config_absent_returns_none() -> None:
    assert mcp_bridge_config({}) is None
    assert mcp_bridge_config({ENV_MCP_ENDPOINT_ID: "acme-sim"}) is None
    assert mcp_bridge_config({ENV_MCP_ENDPOINT_URI: "https://bridge.example.com"}) is None


def test_bridge_config_reads_optional_fields() -> None:
    bridge = mcp_bridge_config(
        {
            **MCP_ENV,
            ENV_MCP_ALLOWED_HOSTS: " Bridge.Example.com , alt.example.com,Bridge.Example.com ",
            ENV_MCP_ALLOW_PRIVATE: "yes",
            ENV_MCP_SECRET_REF: "acme_bridge",
        }
    )
    assert bridge is not None
    assert bridge.endpoint_id == "acme-sim"
    assert bridge.uri == "https://bridge.example.com/simulate"
    assert bridge.allowed_hosts == ("bridge.example.com", "alt.example.com")
    assert bridge.allow_private is True
    assert bridge.secret_ref == "acme_bridge"


@pytest.mark.parametrize("endpoint_id", ["ACME-SIM", "../etc", "", "acme sim", "a" * 65])
def test_bridge_config_rejects_bad_endpoint_id(endpoint_id: str) -> None:
    env = {ENV_MCP_ENDPOINT_ID: endpoint_id, ENV_MCP_ENDPOINT_URI: MCP_ENV[ENV_MCP_ENDPOINT_URI]}
    if not endpoint_id:
        assert mcp_bridge_config(env) is None  # 空值按"未配置"处理
        return
    with pytest.raises(UnsupportedToolError):
        mcp_bridge_config(env)


def test_mcp_backend_available_once_configured() -> None:
    view = {
        item.target_id: item
        for item in execution_target_views(env=MCP_ENV)
    }["verilator@mcp"]
    assert view.available is True
    assert view.backend == "mcp"
    assert view.signoff is False


# --------------------------------------------------------------------------- 能力投影


def test_capability_views_cover_every_backend() -> None:
    views = execution_target_views()
    ids = {view.target_id for view in views}
    for backend in BACKEND_KINDS:
        assert f"verilator@{backend}" in ids
    local = {view.target_id: view for view in views}["verilator@local_process"]
    assert local.available is True
    assert local.coverage is True
    assert local.trace_formats == ("vcd",)
    assert local.signoff is False


def test_capability_views_explain_unavailable_targets() -> None:
    by_id = {view.target_id: view for view in execution_target_views()}
    for view in by_id.values():
        if view.available:
            assert view.unavailable_reason == ""
        else:
            assert view.unavailable_reason
    assert by_id["verilator@mcp"].available is False
    assert by_id["verilator@docker"].available is False
