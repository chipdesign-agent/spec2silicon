"""record → 落盘 → replay 全链路（本地桩端点，**不是真实模型**）。

这组测试证明的是**机制**：

* record 模式写下的录制文件带 prompt 指纹、模型名与时间；
* replay 只凭输入指纹读取，回放结果与录制时逐字节一致；
* 输入变了就拒绝（不猜、不降级、不联网）；
* provenance 标签明确区分"实时推理"与"回放录制"。

真实模型的录制需要凭据与出网，见 ``BLOCKERS.md``；桩端点的输出**不得**被引用为
"模型生成的产物"。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.agent.designers import ExistingRTLDesigner
from app.agent.llm import generate_structured
from app.agent.llm_factory import build_llm
from app.agent.prompts import build_spec_prompt
from app.agent.spec_source import load_spec_yaml, validate_fifo_golden
from app.errors import LLMUnavailableError
from app.graph.deps import WorkflowDeps
from app.graph.nodes import make_spec_node
from app.models.enums import RunStatus
from app.models.specification import DesignSpec
from app.storage.artifact_store import ArtifactStore

pytestmark = pytest.mark.integration

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLE_DIR = REPO_ROOT / "examples" / "fifo"
GOLDEN = load_spec_yaml(EXAMPLE_DIR / "spec.yaml")
REQUIREMENT = "设计一个同步 FIFO：DATA_WIDTH=8，DEPTH=16，同步高有效复位，dout 为寄存器输出。"
PROMPT = build_spec_prompt(REQUIREMENT).text


def _record_env(stub) -> dict[str, str]:  # noqa: ANN001 - 夹具对象
    return {
        "LLM_MODE": "record",
        "LLM_API_KEY": "stub-key-not-secret",
        "LLM_MODEL": "stub-model",
        "LLM_BASE_URL": stub.base_url,
    }


def _record_spec(stub, records: Path) -> DesignSpec:  # noqa: ANN001
    stub.reply_text = GOLDEN.model_dump_json()
    selection = build_llm(_record_env(stub), record_dir=records)
    return generate_structured(selection.client, prompt=PROMPT, schema=DesignSpec)


def test_record_writes_recording_and_replay_reproduces_it(llm_stub, tmp_path: Path) -> None:  # noqa: ANN001
    records = tmp_path / "records"
    recorded = _record_spec(llm_stub, records)

    files = sorted(records.glob("*.json"))
    assert len(files) == 1
    assert llm_stub.requests, "record 模式必须真的调用端点"

    requests_before = len(llm_stub.requests)
    replay = build_llm({"LLM_MODE": "replay"}, record_dir=records)
    replayed = generate_structured(replay.client, prompt=PROMPT, schema=DesignSpec)

    assert replayed.digest() == recorded.digest()
    assert replay.client.consumed == 1
    assert len(llm_stub.requests) == requests_before, "replay 不允许再发请求"

    label = replay.describe()
    assert "非实时推理" in label
    assert str(records) in label


def test_replay_refuses_input_without_recording(llm_stub, tmp_path: Path) -> None:  # noqa: ANN001
    records = tmp_path / "records"
    _record_spec(llm_stub, records)
    requests_before = len(llm_stub.requests)

    replay = build_llm({"LLM_MODE": "replay"}, record_dir=records)
    other_prompt = build_spec_prompt(REQUIREMENT + "另外再加一个 almost_full 输出。").text
    with pytest.raises(LLMUnavailableError, match="录制中没有这次调用"):
        generate_structured(replay.client, prompt=other_prompt, schema=DesignSpec)
    assert len(llm_stub.requests) == requests_before


def test_record_is_idempotent_and_does_not_overwrite(llm_stub, tmp_path: Path) -> None:  # noqa: ANN001
    records = tmp_path / "records"
    first = _record_spec(llm_stub, records)
    path = next(records.glob("*.json"))
    before = path.read_text(encoding="utf-8")

    llm_stub.reply_text = GOLDEN.model_copy(update={"title": "换个标题"}).model_dump_json()
    second = _record_spec(llm_stub, records)

    assert second.digest() == first.digest()
    assert path.read_text(encoding="utf-8") == before, "已写下的录制不得被覆盖"
    assert len(list(records.glob("*.json"))) == 1
    assert len(llm_stub.requests) == 1, "已有录制时不应重复调用端点"


def _deps(store: ArtifactStore, llm, label: str) -> WorkflowDeps:  # noqa: ANN001
    return WorkflowDeps(
        store=store,
        example_dir=EXAMPLE_DIR,
        designer=ExistingRTLDesigner(EXAMPLE_DIR, "rtl/fifo.sv"),
        linter=object(),  # type: ignore[arg-type] - spec 节点不碰 lint
        runner=object(),  # type: ignore[arg-type] - spec 节点不碰仿真
        spec_path=None,
        llm=llm,
        llm_label=label,
    )


def test_spec_node_history_carries_provenance(llm_stub, tmp_path: Path) -> None:  # noqa: ANN001
    records = tmp_path / "records"
    llm_stub.reply_text = GOLDEN.model_dump_json()

    # 录制必须走**与回放完全相同的调用点**：节点会把 JSON Schema 作为 hint 传下去，
    # 指纹包含 hint，所以绕过节点录制会导致回放对不上（这正是我们要的行为）。
    recorded = build_llm(_record_env(llm_stub), record_dir=records)
    record_node = make_spec_node(
        _deps(ArtifactStore(tmp_path / "artifacts-record"), recorded.client, recorded.describe())
    )
    first = record_node({"run_id": "run-p4-record", "requirement": REQUIREMENT})
    assert first["status"] is RunStatus.RUNNING
    assert "录制目录" in first["history"][0].summary

    replay = build_llm({"LLM_MODE": "replay"}, record_dir=records)
    node = make_spec_node(
        _deps(ArtifactStore(tmp_path / "artifacts"), replay.client, replay.describe())
    )
    update = node({"run_id": "run-p4-replay", "requirement": REQUIREMENT})

    assert update["status"] is RunStatus.RUNNING
    summary = update["history"][0].summary
    assert "llm:replay" in summary
    assert "非实时推理" in summary
    assert str(records) in summary
    assert update["spec"].digest() == GOLDEN.digest()
    validate_fifo_golden(update["spec"])


def test_spec_node_reports_missing_recording_honestly(tmp_path: Path) -> None:
    records = tmp_path / "empty-records"
    records.mkdir()
    replay = build_llm({"LLM_MODE": "replay"}, record_dir=records)
    node = make_spec_node(
        _deps(ArtifactStore(tmp_path / "artifacts"), replay.client, replay.describe())
    )

    update = node({"run_id": "run-p4-missing", "requirement": REQUIREMENT})

    assert update["status"] is RunStatus.BLOCKED
    assert update["errors"][0].code == "LLM_UNAVAILABLE"
    assert "artifacts" not in update
