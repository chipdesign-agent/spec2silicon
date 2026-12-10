"""P5c 的纯函数、结构化输出和图路由门禁；不声称执行任何 EDA。"""
from copy import deepcopy
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from app.agent.unified_debug import apply_debug_output, build_debug_execution_graph, debug_prompt
from app.errors import InvalidRequestError
from app.models.design_snapshot import text_digest
from app.verification.debug_models import DebugCheckpoint, DebugExecution, DebugModelPin, DebugOutput

SOURCE = "module fifo(input clk, output logic q);\n    assign q = 1'b0;\nendmodule\n"
SHA = "sha256:" + "a" * 64


def context(source=SOURCE, path="rtl/fifo.sv"):
    return {"sources": {path: {"text": source, "checksum": text_digest(source)}},
            "protected_paths": ["verification/fifo_test.py"], "evidence": [{"checksum": SHA}]}


def output(**edit):
    block = {"path": "rtl/fifo.sv", "search": "assign q = 1'b0;", "replace": "assign q = 1'b1;", **edit}
    return DebugOutput(rationale="修正输出", evidence_checksums=(SHA,), edits=(block,))


def execution(phase="collect"):
    now = datetime.now(UTC)
    return DebugExecution(run_id="1" * 32, stage_id="simulation", status="RUNNING",
                          base_pin_sha256=SHA, manifest_version=1, call_limit=2,
                          model=DebugModelPin(mode="replay", model="test-only", config_digest=SHA, max_calls=2),
                          checkpoint=DebugCheckpoint(phase=phase), created_by="user:test",
                          created_at=now, updated_at=now)


def test_apply_is_atomic_and_does_not_mutate_context():
    data = context()
    before = deepcopy(data)
    assert "assign q = 1'b1;" in apply_debug_output(data, output())["rtl/fifo.sv"]
    assert data == before
    invalid = output().model_copy(update={"edits": (*output().edits, output(search="missing").edits[0])})
    with pytest.raises(InvalidRequestError):
        apply_debug_output(data, invalid)
    assert data == before


@pytest.mark.parametrize(("edit", "reason"), [
    ({"path": "verification/fifo_test.py"}, "FILE_NOT_ALLOWED"),
    ({"path": "other.sv"}, "FILE_NOT_ALLOWED"),
    ({"search": "not present"}, "SEARCH_NOT_UNIQUE"),
    ({"replace": "assign q = 1'b0;"}, "UNCHANGED"),
    ({"search": "input clk", "replace": "input other"}, "INTERFACE_CHANGED"),
    ({"replace": "\n".join(["wire a;"] * 41)}, "EDIT_BUDGET_EXCEEDED"),
    ({"replace": "`include \"evil.svh\""}, "INTERFACE_UNSUPPORTED"),
    ({"replace": "module other(input clk); endmodule"}, "INTERFACE_UNSUPPORTED"),
])
def test_invalid_patch_is_rejected(edit, reason):
    with pytest.raises(InvalidRequestError) as caught:
        apply_debug_output(context(), output(**edit))
    assert caught.value.context["reason"] == reason


def test_anchors_and_source_digest_are_verified():
    data = context()
    data["evidence"] = [{"checksum": "sha256:" + "b" * 64}]
    with pytest.raises(InvalidRequestError) as caught:
        apply_debug_output(data, output())
    assert caught.value.context["reason"] == "EVIDENCE_ANCHOR_INVALID"
    data = context()
    data["sources"]["rtl/fifo.sv"]["checksum"] = SHA
    with pytest.raises(InvalidRequestError) as caught:
        apply_debug_output(data, output())
    assert caught.value.context["reason"] == "BASE_PIN_DRIFT"


def test_headers_and_multimodule_files_fail_closed():
    for data, patch in ((context(path="rtl/fifo.svh"), output(path="rtl/fifo.svh")),
                        (context(SOURCE + "module extra(input clk); endmodule"), output())):
        with pytest.raises(InvalidRequestError):
            apply_debug_output(data, patch)


def test_immutable_default_nettype_and_timescale_are_supported():
    source = "`default_nettype none\n`timescale 1ns/1ps\n" + SOURCE + "`default_nettype wire\n"
    assert apply_debug_output(context(source), output())
    with pytest.raises(InvalidRequestError):
        apply_debug_output(context(source), output(search="`default_nettype none", replace="`default_nettype wire"))


def test_schema_rejects_commands_verdicts_unsafe_paths_and_overspend():
    for extra in ({"command": "arbitrary"}, {"simulation_pass": True}):
        with pytest.raises(ValidationError):
            DebugOutput.model_validate({**output().model_dump(), **extra})
    with pytest.raises(ValidationError):
        output(path="../other.sv")
    with pytest.raises(ValidationError):
        DebugExecution.model_validate({**execution().model_dump(), "calls": 3})


@pytest.mark.parametrize("phase", ["collect", "infer", "apply", "register"])
def test_graph_resumes_at_durable_phase_and_stops_for_approval(phase):
    visited = []
    phases = ["collect", "infer", "apply", "register"]

    def node(name, next_phase):
        def call(state):
            visited.append(name)
            current = state["execution"]
            updates = {"checkpoint": current.checkpoint.model_copy(update={"phase": next_phase})}
            if next_phase == "done":
                updates.update(status="PROPOSED", proposal_id="2" * 32)
            return {"execution": current.model_copy(update=updates)}
        return call

    current = execution(phase)
    graph = build_debug_execution_graph(current, collect=node("collect", "infer"),
        infer=node("infer", "apply"), apply=node("apply", "register"), register=node("register", "done"))
    final = graph.invoke({"execution": current})["execution"]
    assert visited == phases[phases.index(phase):]
    assert final.status == "PROPOSED"
    assert not {"rtl", "prompt", "response"} & set(final.model_dump())


def test_prompt_marks_untrusted_inputs_and_only_exposes_json_contract():
    prompt = debug_prompt(context(), feedback="SEARCH_NOT_UNIQUE")
    assert "evidence_checksums" in prompt and "SEARCH_NOT_UNIQUE" in prompt
    assert "不得声称仿真通过" in prompt


def test_prompt_rejects_oversized_context_without_truncating_sources():
    data = context()
    data["tool_log"] = "x" * 300_001
    with pytest.raises(InvalidRequestError) as caught:
        debug_prompt(data, feedback="")
    assert caught.value.context["reason"] == "CONTEXT_TOO_LARGE"


def test_model_resolution_replay_is_offline_and_freezes_identity(tmp_path):
    from app.errors import LLMUnavailableError
    from app.security.scope import ResourceScope
    from app.verification.debug_service import resolve_debug_model

    providers, settings = Mock(), Mock()
    scope = ResourceScope.workspace_scope("tenant-a", "chip", "main", "user:test")
    env = {"LLM_MODE": "replay", "LLM_MODEL": "test-only", "LLM_RECORD_DIR": str(tmp_path),
           "CDA_LLM_PROVIDER": "offline"}
    model = resolve_debug_model(env=env, scope=scope, model_ref="offline", providers=providers, settings=settings)
    assert model.pin.mode == "replay" and model.pin.provider_id == "offline"
    assert providers.mock_calls == settings.mock_calls == []
    same = resolve_debug_model(env=env, scope=scope, model_ref="offline", providers=providers, settings=settings)
    assert same.pin == model.pin
    with pytest.raises(LLMUnavailableError):
        resolve_debug_model(env=env, scope=scope, model_ref="other", providers=providers, settings=settings)


def test_model_resolution_detects_provider_revision_race(tmp_path, monkeypatch):
    import app.verification.debug_service as module
    from app.agent.llm_factory import build_llm
    from app.errors import ConflictError
    from app.security.scope import ResourceScope
    from app.settings.providers import LLMResolution

    env = {"LLM_MODE": "replay", "LLM_MODEL": "test-only", "LLM_RECORD_DIR": str(tmp_path)}
    resolved = LLMResolution(env=env, source="database", provider_id="account", provider_revision=1)
    resolver = Mock(return_value=resolved)
    monkeypatch.setattr(module, "resolve_llm_config", resolver)
    monkeypatch.setattr(module, "build_llm", Mock(return_value=build_llm(env)))
    providers, settings = Mock(), Mock()
    providers.get.return_value = SimpleNamespace(enabled=True, revision=2, model="test-only", base_url=None)
    scope = ResourceScope.workspace_scope("tenant-a", "chip", "main", "user:test")
    with pytest.raises(ConflictError) as caught:
        module.resolve_debug_model(env=env, scope=scope, model_ref="account", providers=providers, settings=settings)
    assert caught.value.context["reason"] == "MODEL_CONFIG_DRIFT"
    assert resolver.call_args.kwargs["tenant_id"] == scope.tenant
    providers.get.assert_called_once_with("tenant-a", "account")


def test_background_worker_capacity_and_shutdown():
    from threading import Event

    from app.security.scope import ResourceScope
    from app.verification.debug_worker import DebugWorker

    scope = ResourceScope.workspace_scope("tenant-a", "chip", "main", "user:test")
    service, authorize = Mock(), Mock()
    entered, finish = Event(), Event()
    service.store.pending.return_value = [(scope, "1" * 32), (scope, "2" * 32)]

    def execute(**kwargs):
        kwargs["authorize"](execution())
        entered.set()
        assert finish.wait(5)

    service.execute.side_effect = execute
    worker = DebugWorker(service, authorize=authorize, capacity=1)
    try:
        assert worker.tick() == 1 and entered.wait(5)
        assert worker.tick() == 0
        assert service.execute.call_count == 1
        authorize.assert_called_once_with(scope, "user:test", "1" * 32)
    finally:
        finish.set()
        worker.close()
    assert worker.tick() == 0
    with pytest.raises(RuntimeError):
        worker.start()


@pytest.mark.parametrize("reason", ["DEBUG_BUSY", "DEBUG_FENCED", "DEBUG_CAPACITY", "DEBUG_SHUTDOWN"])
def test_worker_transient_conflict_never_overwrites_state(reason):
    from app.errors import ConflictError
    from app.verification.debug_worker import DebugWorker

    service = Mock()
    service.execute.side_effect = ConflictError("test", reason=reason)
    worker = DebugWorker(service, authorize=Mock())
    try:
        worker._execute(Mock(), "1" * 32)
    finally:
        worker.close()
    service.store.block_unowned.assert_not_called()


def test_worker_blocks_only_observed_fence_and_does_not_log_error_body(caplog):
    from app.errors import AccessDeniedError
    from app.verification.debug_worker import DebugWorker

    service, scope = Mock(), Mock()

    def execute(**kwargs):
        kwargs["authorize"](execution().model_copy(update={"fence": 4}))

    service.execute.side_effect = execute
    denied = Mock(side_effect=AccessDeniedError("test-private-value"))
    worker = DebugWorker(service, authorize=denied)
    try:
        worker._execute(scope, "1" * 32)
    finally:
        worker.close()
    service.store.block_unowned.assert_called_once()
    assert service.store.block_unowned.call_args.kwargs["fence"] == 4
    service.get.assert_not_called()
    assert "test-private-value" not in caplog.text
