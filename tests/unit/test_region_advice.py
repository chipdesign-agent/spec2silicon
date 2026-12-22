from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from app.design.region_advice import RegionAdviceService, RegionBinding, RegionQuestion, _edit, _region_facts, _target
from app.design.structure import StructureDocument
from app.errors import ConflictError, InvalidRequestError, LLMUnavailableError
from tests.unit.test_draft_assets import DESIGN_ID, canvas

DIGEST = "sha256:" + "1" * 64
RTL = """module m(input logic a, output logic y);
  assign y = a;
endmodule
"""


def question(**changes):
    return RegionQuestion.model_validate(
        {
            "block_ids": ["b2"],
            "structure_version": 2,
            "structure_checksum": DIGEST,
            "base_revision_id": None,
            "question": "What drives this?",
            "intent": "analyze",
            **changes,
        }
    )


def test_region_includes_boundary_but_not_unrelated_block_ports():
    graph = StructureDocument.from_canvas(design_id=DESIGN_ID, document=canvas())
    facts = _region_facts(graph, question())
    assert {f.id for f in facts} == {"block:b2", "net:n1"}
    assert "boundary, read-only" in next(f.detail for f in facts if f.id == "net:n1")
    assert "undriven" not in next(f.detail for f in facts if f.id == "block:b2")
    assert [f.id for f in _region_facts(graph, question(block_ids=[], net_ids=["n1"]))] == ["net:n1"]
    with pytest.raises(InvalidRequestError):
        _region_facts(graph, question(scope_id="b1"))
    with pytest.raises(ValidationError):
        question(block_ids=[], net_ids=[])
    with pytest.raises(ValidationError):
        question(block_ids=["b2", "b2"])


def test_unconfigured_model_returns_facts_and_never_reads_source():
    revisions = Mock()
    revisions.store.get.return_value = SimpleNamespace(head_revision_id=None, status="active")
    graph = StructureDocument.from_canvas(design_id=DESIGN_ID, document=canvas())
    revisions.drafts.read.return_value = (SimpleNamespace(version=2, prepared=SimpleNamespace(checksum=DIGEST)), graph)
    scope = SimpleNamespace(scope_key="workspace:fixture")
    selector = Mock(side_effect=LLMUnavailableError("not configured"))
    kwargs = dict(scope=scope, design_id=DESIGN_ID, actor="user:test", select_model=selector, now=None)
    service = RegionAdviceService(revisions)
    result = service.advise(request=question(), **kwargs)
    assert result.model_state == "unavailable" and result.facts
    assert result.proposal is None and result.targets == ()
    revisions.read.assert_not_called()
    with pytest.raises(ConflictError):
        service.advise(request=question(structure_version=3), **kwargs)
    selector.assert_called_once_with()


def test_external_target_requires_frozen_checksum_and_never_uses_boundary_only():
    revisions = Mock()
    revisions.objects.read_ref.return_value = RTL.encode()
    file = SimpleNamespace(path="rtl/m.sv", file_digest=DIGEST, size_bytes=len(RTL), role="source", artifact=object())
    ref = SimpleNamespace(path=file.path, checksum=DIGEST, module="m")
    snapshot = SimpleNamespace(source=SimpleNamespace(files=(file,)),
                               structure=SimpleNamespace(blocks={"b2": SimpleNamespace(external_source=ref)}))
    service = RegionAdviceService(revisions)
    targets = service._targets(snapshot, question())
    assert [(t.origin, t.first_line, t.last_line) for t, _ in targets] == [("external", 2, 2)]
    assert service._targets(snapshot, question(block_ids=[], net_ids=["n1"])) == []
    ref.checksum = "sha256:" + "2" * 64
    assert service._targets(snapshot, question()) == []
    revisions.objects.read_ref.assert_called_once_with(file.artifact)


def test_target_and_diff_are_limited_to_explicit_module_body():
    bind = RegionBinding(path="rtl/m.sv", checksum=DIGEST, first_line=2, last_line=2)
    target = _target(RTL, bind, "manual")
    modified, before, after, diff = _edit(RTL, target, "assign y = a;", "assign y = ~a;")
    assert target.module == "m" and "-  assign y = a;" in diff and "+  assign y = ~a;" in diff
    assert before.strip() == "assign y = a;" and after.strip() == "assign y = ~a;"
    assert modified == RTL.replace("= a", "= ~a")
    with pytest.raises(InvalidRequestError):
        _target(RTL, bind.model_copy(update={"first_line": 1}), "manual")
    with pytest.raises(InvalidRequestError):
        _target(RTL + RTL, bind, "manual")
    with pytest.raises(InvalidRequestError):
        _target(RTL, bind, "external", "wrong_module")
    with pytest.raises(InvalidRequestError):
        _edit(RTL, target, "module m", "module g")
    with pytest.raises(InvalidRequestError):
        _edit(RTL, target, "assign y = a;", "assert (a);")
    with pytest.raises(InvalidRequestError):
        _edit(RTL, target, "assign y = a;", "assign y = a;")
