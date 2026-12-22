"""v3 图→RTL 候选端点：授权、身份一致性、错误传播与"不写草稿"。

生成本身是模型行为，单元检查在 ``test_diagram_rtl.py``；这里只验证路由层：
谁可以调、请求必须与已登记设计一致、失败原样传播、成功不落任何状态。
"""

from __future__ import annotations

from typing import Any

import pytest

from app.design.diagram_rtl import CandidateFile, DiagramGenerateView, DiagramPort
from app.errors import LLMUnavailableError
from app.security.scope import Role
from tests.unit.test_design_api_v3 import BASE, _client, _create  # noqa: PLC2701

BLOCKS = [
    {"id": "clk", "name": "clk", "kind": "io", "width": 1, "io_direction": "input",
     "ports": [{"id": "p1", "name": "clk", "direction": "output", "width": 1}]},
    {"id": "dout", "name": "dout", "kind": "io", "width": 8, "io_direction": "output",
     "ports": [{"id": "p1", "name": "dout", "direction": "input", "width": 8}]},
]

RTL = "module fifo(input logic clk, output logic [7:0] dout);\nendmodule\n"


def payload(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "design_key": "fifo",
        "top_module": "fifo",
        "requirement": "Drive dout from clk; behaviour comes from the registered spec.",
        "blocks": BLOCKS,
        "nets": [],
    }
    body.update(overrides)
    return body


def view() -> DiagramGenerateView:
    return DiagramGenerateView(
        design_key="fifo",
        top_module="fifo",
        files=(CandidateFile(path="rtl/fifo.sv", text=RTL),),
        ports=(
            DiagramPort(id="clk", name="clk", direction="input", width=1),
            DiagramPort(id="dout", name="dout", direction="output", width=8),
        ),
        checks=("clk: input[1] matches the diagram",),
        rationale="scripted",
        provenance="injected（非真实模型）",
        mode="scripted",
        spec_source="registry",
        spec_digest="sha256:" + "0" * 64,
        attempts=1,
    )


def test_success_returns_candidate_and_writes_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    selected = object()
    monkeypatch.setattr("app.api.v3.model_connections.web_selection", lambda *a, **k: selected)

    def candidate(*args, **kwargs):
        assert kwargs["selection"] is selected and kwargs["env"] == {}
        return view()

    monkeypatch.setattr("app.api.v3.designs.generate_diagram_rtl", candidate)
    with _client() as (client, world):
        design_id = _create(client, "fifo")["design_id"]
        response = client.post(f"{BASE}/{design_id}/generate", json=payload())
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["generated"] is True
        assert body["files"][0]["path"] == "rtl/fifo.sv"
        assert body["disclaimer"]
        assert world.drafts == {}


def test_design_identity_must_match_the_registered_design() -> None:
    with _client() as (client, _):
        design = _create(client, "fifo")
        design_id = design["design_id"]
        wrong_key = client.post(f"{BASE}/{design_id}/generate", json=payload(design_key="uart"))
        assert wrong_key.status_code == 422
        wrong_top = client.post(f"{BASE}/{design_id}/generate", json=payload(top_module="other"))
        assert wrong_top.status_code == 422


def test_viewer_cannot_generate(monkeypatch: pytest.MonkeyPatch) -> None:
    called: list[object] = []
    monkeypatch.setattr(
        "app.api.v3.designs.generate_diagram_rtl", lambda *a, **k: called.append(a) or view()
    )
    with _client(role=Role.VIEWER) as (client, _):
        # 授权先于查库：读不到设计也不能先泄露存在性，模型更不能被调用。
        denied = client.post(f"{BASE}/{'1' * 32}/generate", json=payload())
        assert denied.status_code == 403
        assert called == []


def test_missing_llm_is_reported_as_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    def _unavailable(*_: Any, **__: Any) -> DiagramGenerateView:
        raise LLMUnavailableError("模型未配置")

    monkeypatch.setattr("app.api.v3.model_connections.web_selection", _unavailable)
    with _client() as (client, _):
        design_id = _create(client, "fifo")["design_id"]
        response = client.post(f"{BASE}/{design_id}/generate", json=payload())
        assert response.status_code == 503


def test_unknown_design_is_404_before_any_model_call() -> None:
    with _client() as (client, _):
        missing = client.post(f"{BASE}/{'0' * 32}/generate", json=payload())
        assert missing.status_code == 404
