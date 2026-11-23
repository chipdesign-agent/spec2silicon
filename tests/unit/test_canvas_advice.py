"""画布 AI 建议：输入上限、提示词上下文、LLM 不可用与结构化校验。

这里只证明**建议链路的契约**（模型输出必须过 Pydantic、未配置一律 503），
不证明任何设计正确性：建议不是仿真/lint/形式结论。
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.agent.llm import ScriptedLLM
from app.api.v2.app import ApiV2Settings, create_v2_app
from app.canvas.advice import (
    CanvasAdviceRequest,
    advise,
    build_advice_prompt,
)
from app.errors import LLMUnavailableError, StructuredOutputError
from app.runtime.workspace import repository_root

ROOT = repository_root()

REQUEST = CanvasAdviceRequest.model_validate(
    {
        "design": "fifo",
        "focus_module_id": "m2",
        "question": "Review the pointer block and check width issues.",
        "modules": [
            {
                "id": "m1",
                "name": "clk",
                "kind": "io",
                "width": 1,
                "ports": [{"id": "p1", "name": "clk", "direction": "output", "width": 1}],
            },
            {
                "id": "m2",
                "name": "wr_ptr",
                "kind": "register",
                "width": 4,
                "ports": [
                    {"id": "p1", "name": "d", "direction": "input", "width": 4},
                    {"id": "p2", "name": "clk", "direction": "input", "width": 1},
                    {"id": "p3", "name": "q", "direction": "output", "width": 4},
                ],
            },
            {
                "id": "m3",
                "name": "full_logic",
                "kind": "logic",
                "width": 5,
                "ports": [
                    {"id": "p1", "name": "a", "direction": "input", "width": 5},
                    {"id": "p2", "name": "y", "direction": "output", "width": 1},
                ],
            },
        ],
        "nets": [
            {"from_module": "m1", "from_port": "p1", "to_module": "m2", "to_port": "p2"},
            {"from_module": "m2", "from_port": "p3", "to_module": "m3", "to_port": "p1"},
            {"from_module": "m9", "from_port": "p1", "to_module": "m2", "to_port": "p1"},
        ],
    }
)

VALID = (
    '{"summary": "The pointer input is undriven and one net is 4 bits wide.",'
    ' "items": [{"title": "Drive the pointer input",'
    ' "detail": "wr_ptr.d has no driver in this diagram.",'
    ' "severity": "warning", "basis": "wiring"}]}'
)


def test_request_rejects_unknown_fields_and_unknown_focus() -> None:
    payload = REQUEST.model_dump(mode="json")
    with pytest.raises(ValidationError):
        CanvasAdviceRequest.model_validate({**payload, "trusted": True})
    with pytest.raises(ValidationError):
        CanvasAdviceRequest.model_validate({**payload, "focus_module_id": "m404"})


def test_prompt_carries_wiring_and_registered_spec() -> None:
    prompt = build_advice_prompt(
        REQUEST,
        ("design=fifo v1：同步 FIFO", "- FR-001: count 直接产生 full/empty"),
        "复位策略：同步高有效复位",
    )
    assert "wr_ptr" in prompt
    assert "clk[1] -> wr_ptr.clk[1]" in prompt
    assert "width mismatch" in prompt
    assert "FR-001" in prompt
    assert "未驱动输入：wr_ptr.d[4]" in prompt
    assert "被忽略的线（端点不存在）：1" in prompt
    assert "不得声称仿真通过" in prompt


def test_advice_returns_validated_items_and_context() -> None:
    view = advise(
        REQUEST,
        env={},
        root=ROOT,
        llm=ScriptedLLM([VALID]),
        provenance="scripted（测试用，非真实模型）",
    )
    assert view.generated is True
    assert view.mode == "scripted"
    assert view.provenance == "scripted（测试用，非真实模型）"
    assert view.items[0].basis == "wiring"
    assert view.context.focus_module == "wr_ptr"
    assert view.context.undriven_inputs == ("wr_ptr.d[4]",)
    assert view.context.width_mismatches == ("wr_ptr.q[4] -> full_logic.a[5]",)
    assert view.context.ignored_nets == 1
    assert view.context.specification_version >= 1
    assert view.context.specification_digest.startswith("sha256:")
    assert "not a simulation" in view.disclaimer


def test_advice_gives_up_on_invalid_model_output() -> None:
    with pytest.raises(StructuredOutputError):
        advise(REQUEST, env={}, root=ROOT, llm=ScriptedLLM(["not json", "{}"]))


def test_advice_without_configured_llm_is_unavailable() -> None:
    with pytest.raises(LLMUnavailableError) as caught:
        advise(REQUEST, env={}, root=ROOT)
    assert caught.value.http_status == 503
    assert "NOT_CONFIGURED" in caught.value.message


class _StubManager:
    """路由测试只用到 close；建议端点不触碰运行记录。"""

    artifacts = None
    records = SimpleNamespace(schema_version=1, path=Path("state.sqlite3"))

    def close(self) -> None:
        return


def test_http_advice_maps_unconfigured_llm_to_503(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("LLM_MODE", "LLM_API_KEY", "LLM_MODEL", "LLM_BASE_URL", "LLM_RECORD_DIR"):
        monkeypatch.delenv(name, raising=False)
    app = create_v2_app(manager=_StubManager(), settings=ApiV2Settings())
    with TestClient(app) as client:
        response = client.post("/v2/canvas/advice", json=REQUEST.model_dump(mode="json"))
    assert response.status_code == 503
    body = response.json()
    assert body["code"] == "LLM_UNAVAILABLE"
    assert "NOT_CONFIGURED" in body["message"]
