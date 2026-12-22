from pathlib import Path
from types import SimpleNamespace

import pytest

from app.agent.llm import ScriptedLLM
from app.agent.provenance import LLMMode, LLMProvenance
from app.design.models import ReviewedTemplate, TemplateConfig, TemplateSelection, TemplateSuggestion
from app.design.revision_assets import revision_identity
from app.design.structure import StructureDocument
from app.design.template_advice import AdviceRequest, advise
from app.design.template_builder import builder_options, materialize, preview
from app.errors import InvalidRequestError, LLMUnavailableError, PreconditionFailedError
from app.storage.artifact_store import ArtifactStore


def _review(selection: TemplateSelection) -> ReviewedTemplate:
    return ReviewedTemplate(**selection.model_dump(), checksum=preview(selection).checksum)


@pytest.mark.parametrize("option", builder_options(), ids=lambda o: o.template)
def test_review_matches_materialized_source(tmp_path: Path, option) -> None:
    config = TemplateConfig(template=option.template, parameters=option.defaults)
    selection = TemplateSelection(config=config)
    view = preview(selection)
    draft = materialize("a" * 32, _review(selection), ArtifactStore(tmp_path))
    assert draft.files[0].file_digest == view.base_checksum
    assert draft.assets[0].path == "verification/plan.json"
    identity = revision_identity(draft, StructureDocument(design_id=draft.design_id), "unit")
    assert identity.assets[0].checksum == draft.assets[0].artifact.checksum
    assert draft.parameters == option.defaults
    assert draft.declared_ports == view.ports
    assert draft.design_configuration.verification_package == ("legacy" if option.registered else "experimental")
    assert view.cases and view.requirements
    assert view.lint_receipt and "Verilator" in view.lint_receipt


def test_custom_fifo_is_not_golden(tmp_path: Path) -> None:
    def offline():
        raise LLMUnavailableError("offline", reason="MODEL_NOT_CONFIGURED")

    rec = advise(AdviceRequest(requirement="跨时钟域 32-bit FIFO 深度 16 200MHz"), offline)
    assert rec.source == "local" and rec.config and rec.config.template == "async_fifo"
    selection = TemplateSelection(config=rec.config)
    view = preview(selection)
    assert view.package == "experimental" and not view.visible_tests
    assert "32" in view.rtl and sum(p.width == 32 for p in view.ports) == 2
    request = _review(selection)
    draft = materialize("a" * 32, request, ArtifactStore(tmp_path))
    assert draft.design_configuration.synthesis.clock_period_ns == 5
    assert draft.parameters == {"DATA_WIDTH": 32, "DEPTH": 16}
    request.config.parameters["DEPTH"] = 64
    with pytest.raises(PreconditionFailedError):
        materialize("b" * 32, request, ArtifactStore(tmp_path))
    request.config.parameters["DEPTH"] = 3
    with pytest.raises(InvalidRequestError):
        preview(request)


def test_enhanced_and_proposal_boundaries(tmp_path: Path) -> None:
    config = TemplateConfig(template="uart", parameters={"BIT_CYCLES": 16})
    assert preview(TemplateSelection(config=config)).package == "enhanced-v1"
    config = TemplateConfig(template="gpio")
    proposal = TemplateSuggestion(cases=("reset",), testbench="module tb; endmodule",
                                  assertions="module checks; endmodule",
                                  original="sampled <= sync1;", replacement="sampled <= ~sync1;")
    selection = TemplateSelection(config=config, suggestion=proposal)
    assert "~sync1" in preview(selection).diff
    assert preview(selection).lint_receipt is None
    draft = materialize("c" * 32, _review(selection), ArtifactStore(tmp_path))
    assert len(draft.assets) == 3 and draft.compile_order == ("rtl/gpio.sv",)
    invalid = proposal.model_copy(update={"original": "input logic clk"})
    with pytest.raises(InvalidRequestError):
        preview(TemplateSelection(config=config, suggestion=invalid))


def test_structured_replay_for_variant_and_test_only() -> None:
    config = TemplateConfig(template="gpio")
    suggestion = TemplateSuggestion(cases=("Synchronizer latency",), testbench="module tb; endmodule",
                                    assertions="module prop; endmodule", original="sampled <= sync1;",
                                    replacement="sampled <= ~sync1;")
    client = ScriptedLLM([suggestion.model_dump_json(), suggestion.model_dump_json()])
    model = SimpleNamespace(client=client, provenance=LLMProvenance(LLMMode.REPLAY, "scripted", recording="unit"))
    result = advise(AdviceRequest(requirement="Invert sampled data", task="variant", config=config), lambda: model)
    assert result.suggestion == suggestion and result.source == model.provenance.label()
    from app.errors import StructuredOutputError
    with pytest.raises(StructuredOutputError):
        advise(AdviceRequest(requirement="Only generate tests", task="verification", config=config), lambda: model)


def test_rule_selection_never_resolves_a_model_or_rounds_invalid_goals() -> None:
    def no_provider():
        pytest.fail("a local match must never call a model")

    for requirement in ("FIFO depth 7", "32-bit FIFO 300MHz", "unknown"):
        result = advise(AdviceRequest(task="match", requirement=requirement), no_provider)
        assert not result.config and result.source == "local"
