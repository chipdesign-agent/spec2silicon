"""Plan schema 2 完整输入的结构冻结：零命令入口、顺序无关摘要、红线 4 基准。

这里只验「能不能构造出来」，不验「本机能不能跑」——后者属于
:mod:`app.verification.preflight_service`。旁表的写入语义在
``tests/integration/test_verification_plan_mysql.py``。
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.errors import InvalidRequestError
from app.security.scope import ResourceScope
from app.verification.plan_models import (
    MAX_REPAIR_GENERATIONS,
    PROTECTED_ROLES,
    AgentRepairPolicy,
    AssetRole,
    PlanAsset,
    PlanAssets,
    PlanBindingRecord,
    PlanInputPin,
    StageProvider,
    parse_plan_pin,
)

REV = "a" * 32
WV = "b" * 32
PV = "c" * 32
NOW = datetime(2026, 12, 5, 12, 0, 0, tzinfo=UTC)
SCOPE = ResourceScope.workspace_scope("plan-models", "chip", "w-1", "user:plan")


def _file(path: str, role: str, digest: str, size: int = 100) -> dict[str, object]:
    return {"path": path, "role": role, "checksum": "sha256:" + digest * 64,
            "size_bytes": size}


def _assets(**overrides: object) -> PlanAssets:
    base: dict[str, object] = {
        "files": [
            _file("tb/test_fifo.py", "testbench", "1"),
            _file("tb/model.py", "reference_model", "2", 80),
        ],
        "expected_tests": 7,
    }
    base.update(overrides)
    return PlanAssets.model_validate(base)


def _pin(**overrides: object) -> PlanInputPin:
    base: dict[str, object] = {
        "revision_id": REV,
        "workflow_version_id": WV,
        "simulator_profile_version_id": PV,
        "resources": {"cpus": 2, "memory_mib": 4096, "timeout_s": 900},
        "providers": [
            {"stage": "simulation", "backend": "local", "recipe": "default"},
            {"stage": "formal", "backend": "provider", "provider_id": "prov-1",
             "recipe": "sby-smt", "max_attempts": 2},
        ],
        "assets": _assets(),
        "seed": 42,
    }
    base.update(overrides)
    return PlanInputPin.model_validate(base)


# ------------------------------------------------------------ 命令注入入口


def test_pin_payload_has_no_command_fields() -> None:
    """正文里根本不存在 argv/args/image/script 这类键：多写就是 422。"""

    for injected in ("compile_args", "argv", "command", "args", "image",
                     "script", "env", "cwd", "shell"):
        with pytest.raises(ValidationError):
            PlanInputPin.model_validate({**_pin().payload(), injected: ["x"]})


def test_recipe_rejects_shell_metacharacters() -> None:
    for recipe in ("rm -rf /", "a;reboot", "$(id)", "x" + chr(96) + "id" + chr(96),
                   "a|b", "a&&b", "a>b", "sby/../x", "UPPER", "-leading-dash", ""):
        with pytest.raises(ValidationError, match="配方名"):
            StageProvider.model_validate({"stage": "lint", "recipe": recipe})


def test_accepts_plain_recipe_names() -> None:
    assert StageProvider.model_validate(
        {"stage": "lint", "recipe": "sby-smt2.0-plus"}
    ).recipe == "sby-smt2.0-plus"


def test_backend_and_provider_id_are_mutually_exclusive() -> None:
    with pytest.raises(ValidationError, match="provider_id"):
        StageProvider.model_validate({"stage": "lint", "backend": "provider"})
    with pytest.raises(ValidationError, match="provider"):
        StageProvider.model_validate(
            {"stage": "lint", "backend": "local", "provider_id": "prov-1"})


def test_stage_outside_allowed_set_is_rejected() -> None:
    # openroad 属于后端演示位，不允许在 Plan 里声明交付后端。
    with pytest.raises(ValidationError, match="不在 Plan 允许列表"):
        StageProvider.model_validate({"stage": "openroad", "backend": "local"})


# ---------------------------------------------------------------- 资产清单


def test_asset_path_cannot_escape_the_revision() -> None:
    for path in ("../etc/passwd", "/abs/x.py", "tb/../model.py", "tb//model.py",
                 "-tb/x.py", "tb/x.py.", "CON.py", "a" * 241):
        with pytest.raises(ValidationError):
            PlanAsset.model_validate(
                {"path": path, "role": "testbench", "checksum": "sha256:" + "1" * 64,
                 "size_bytes": 10})


def test_assets_require_a_testbench_and_non_empty_list() -> None:
    with pytest.raises(ValidationError, match="testbench"):
        _assets(files=[_file("tb/model.py", "reference_model", "2")])
    with pytest.raises(ValidationError):
        _assets(files=[], expected_tests=1)


def test_entry_file_must_be_in_the_manifest() -> None:
    with pytest.raises(ValidationError, match="entry_file"):
        _assets(entry_file="tb/nope.py")
    assert _assets(entry_file="tb/model.py").entry_file == "tb/model.py"


def test_case_insensitive_duplicate_paths_are_rejected() -> None:
    with pytest.raises(ValidationError, match="重复"):
        _assets(files=[
            _file("tb/A.py", "testbench", "1"),
            _file("tb/a.py", "reference_model", "2"),
        ])


def test_protected_digest_covers_only_red_line_four_roles() -> None:
    """红线 4 的比对基准：testbench/reference_model/assertions 计入，support/constraints 不计。"""

    assert {role for role in PROTECTED_ROLES} == {
        AssetRole.TESTBENCH, AssetRole.REFERENCE_MODEL, AssetRole.ASSERTIONS}
    assert AssetRole.SUPPORT not in PROTECTED_ROLES
    plain = _assets()
    with_support = _assets(files=[
        _file("tb/test_fifo.py", "testbench", "1"),
        _file("tb/model.py", "reference_model", "2"),
        _file("docs/notes.md", "support", "3"),
    ])
    assert plain.protected_digest == with_support.protected_digest
    changed = _assets(files=[
        _file("tb/test_fifo.py", "testbench", "9"),
        _file("tb/model.py", "reference_model", "2"),
    ])
    assert changed.protected_digest != plain.protected_digest


def test_asset_array_order_does_not_change_digests() -> None:
    a = _assets(files=[
        _file("tb/test_fifo.py", "testbench", "1"),
        _file("tb/model.py", "reference_model", "2"),
    ])
    b = _assets(files=[
        _file("tb/model.py", "reference_model", "2"),
        _file("tb/test_fifo.py", "testbench", "1"),
    ])
    # 清单按路径固化顺序，因此两个排列产生同一份保护摘要。
    assert [item.path for item in a.files] == [item.path for item in b.files]
    assert a.protected_digest == b.protected_digest
    assert _pin(assets=a).checksum == _pin(assets=b).checksum


# ---------------------------------------------------------------- Agent 预算


def test_disabled_agent_must_zero_every_budget() -> None:
    with pytest.raises(ValidationError, match="必须为 0"):
        AgentRepairPolicy.model_validate(
            {"enabled": False, "max_generations": 1, "max_iterations": 0,
             "llm_calls_budget": 0})
    with pytest.raises(ValidationError, match="不能指定模型"):
        AgentRepairPolicy.model_validate({"enabled": False, "model_ref": "gpt-x"})
    off = AgentRepairPolicy.model_validate({"enabled": False})
    assert (off.max_generations, off.max_iterations, off.llm_calls_budget) == (0, 0, 0)


def test_enabled_agent_needs_real_budgets() -> None:
    for payload in (
        {"enabled": True, "max_generations": 0, "max_iterations": 1, "llm_calls_budget": 1},
        {"enabled": True, "max_generations": 1, "max_iterations": 1, "llm_calls_budget": 0},
        {"enabled": True, "max_generations": 1, "max_iterations": 0, "llm_calls_budget": 1},
    ):
        with pytest.raises(ValidationError, match="Agent 修复"):
            AgentRepairPolicy.model_validate(payload)


def test_repair_generations_capped_at_the_workflow_limit() -> None:
    with pytest.raises(ValidationError):
        AgentRepairPolicy.model_validate(
            {"enabled": True, "max_generations": MAX_REPAIR_GENERATIONS + 1,
             "max_iterations": 1, "llm_calls_budget": 1})


def test_enabled_agent_requires_a_fixed_seed() -> None:
    agent = {"enabled": True, "max_generations": 2, "max_iterations": 6,
             "llm_calls_budget": 12}
    with pytest.raises(ValidationError, match="随机种子"):
        _pin(agent=agent, seed=None)
    assert _pin(agent=agent, seed=7).agent.max_generations == 2


# ------------------------------------------------------------------ 冻结结构


def test_simulation_stage_must_be_pinned() -> None:
    with pytest.raises(ValidationError, match="simulation"):
        _pin(providers=[{"stage": "lint", "backend": "local"}])


def test_duplicate_stage_backends_are_rejected() -> None:
    with pytest.raises(ValidationError, match="重复"):
        _pin(providers=[
            {"stage": "simulation", "backend": "local"},
            {"stage": "simulation", "backend": "local"},
        ])


def test_provider_backend_appears_in_remote_stages() -> None:
    assert _pin().remote_stages == ("formal",)
    assert _pin(providers=[{"stage": "simulation", "backend": "local"}]).remote_stages == ()


def test_pin_order_does_not_change_checksum() -> None:
    good = _pin()
    reordered = _pin(providers=[
        {"stage": "formal", "backend": "provider", "provider_id": "prov-1",
         "recipe": "sby-smt", "max_attempts": 2},
        {"stage": "simulation", "backend": "local", "recipe": "default"},
    ])
    assert reordered.checksum == good.checksum


def test_payload_roundtrips_through_json() -> None:
    good = _pin()
    dumped = json.loads(json.dumps(good.payload()))
    assert dumped["schema"] == 2
    assert parse_plan_pin(dumped).checksum == good.checksum


def test_changing_any_frozen_field_changes_checksum() -> None:
    good = _pin()
    assert _pin(seed=good.seed + 1).checksum != good.checksum
    assert _pin(repeats=2).checksum != good.checksum
    assert _pin(accept_clamp=True).checksum != good.checksum
    assert _pin(top_module="fifo").checksum != good.checksum
    assert _pin(resources={"cpus": 4, "memory_mib": 4096, "timeout_s": 900}).checksum \
        != good.checksum


def test_expected_tests_is_exposed_for_the_verdict_gate() -> None:
    # 判定门槛要用预期测试数（红线 1：tests/failures 数量必须对得上）。
    assert _pin().expected_tests == 7
    with pytest.raises(ValidationError):
        _assets(expected_tests=0)


# ------------------------------------------------------------- 旁表行与解析


def test_binding_record_requires_matching_checksum() -> None:
    pin = _pin()
    record = PlanBindingRecord(
        plan_binding_id="d" * 32, scope=SCOPE, design_id="e" * 32, task_id="f" * 32,
        plan_version_id="1" * 32, pin=pin, checksum=pin.checksum,
        created_by="user:plan", created_at=NOW,
    )
    assert record.pin is pin
    with pytest.raises(ValueError, match="checksum"):
        PlanBindingRecord(
            plan_binding_id="d" * 32, scope=SCOPE, design_id="e" * 32, task_id="f" * 32,
            plan_version_id="1" * 32, pin=pin, checksum="sha256:" + "0" * 64,
            created_by="user:plan", created_at=NOW,
        )


def test_parse_rejects_non_object_and_unknown_schema() -> None:
    for raw in (None, [], "x", 7):
        with pytest.raises(InvalidRequestError, match="不是对象"):
            parse_plan_pin(raw)
    with pytest.raises(InvalidRequestError, match="schema 未知"):
        parse_plan_pin({**_pin().payload(), "schema": 3})
    with pytest.raises(InvalidRequestError, match="schema 未知"):
        parse_plan_pin({**_pin().payload(), "schema": 1})


def test_parse_reports_invalid_input_as_a_request_error_not_a_crash() -> None:
    payload = _pin().payload()
    payload["revision_id"] = "not-an-id"
    with pytest.raises(InvalidRequestError, match="不合法"):
        parse_plan_pin(payload)
