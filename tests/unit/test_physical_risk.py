from types import SimpleNamespace
from unittest.mock import Mock

from pydantic import ValidationError

from app.agent.llm import ScriptedLLM
from app.errors import ConflictError, InvalidRequestError
from app.tools.eda.physical_changes import baseline_for
from app.tools.eda.physical_risk import ManualTrial, RtlPreview, derive_physical_rtl
from app.tools.eda.orfs import OrfsPPA, OrfsReport
from app.tools.eda.physical_risk import collect_physical_risk, review_physical
from app.errors import SecretLeakError, StructuredOutputError
import pytest


def report(**values: float) -> OrfsReport:
    return OrfsReport(status="OK", run_id="run1", platform="sky130hd", design="top",
                      isolation="docker", ppa=OrfsPPA(**values), route_drc_violations=2)


def test_risk_uses_only_reported_values_and_never_infers_temperature() -> None:
    evidence = collect_physical_risk(run_id="run1", revision_id="rev1", status="succeeded",
                                     report=report(setup_ws_ns=-0.3, power_total_w=1.2))
    findings = {item.category: item for item in evidence.findings}
    assert findings["setup"].state == "risk"
    assert findings["hold"].state == "unknown"
    assert findings["drc"].state == "risk"
    assert findings["power"].state == "observed"
    assert findings["thermal"].state == "unknown"
    assert not evidence.signoff
    assert {item.id for item in evidence.facts} == {"setup_ws_ns", "power_total_w", "route_drc_violations"}


@pytest.fixture
def physical_run():
    return SimpleNamespace(run_id='a' * 32, runner_run_id='run1', revision_id='rev1', design_id='design1',
                           status='succeeded', platform='sky130hd', top_module='top', report=report(),
                           params={'core_utilization': 70, 'clock_period_ns': 10, 'clock_port': 'clk'})


@pytest.mark.parametrize('kind', ['padding', 'blockage', 'move', 'macro'])
def test_local_constraint_preserves_settings_and_checks_def(physical_run, kind):
    region = dict(def_checksum='sha256:' + 'a' * 64, um_per_dbu=0.001,
                  bbox_dbu=dict(minX=100, minY=100, maxX=900, maxY=900))
    op = {'kind': kind}
    if kind == 'padding':
        op['sites'] = 2
    elif kind in ('move', 'macro'):
        op.update(instance='u1', x_um=1.2, y_um=1.0)
    manual = ManualTrial(intent='manual', region=region, placement=op)
    baseline = baseline_for(physical_run, None, 'top.v').model_copy(update={'region': manual.region})
    evidence = collect_physical_risk(run_id=physical_run.run_id, revision_id='rev1', status='succeeded', report=report())
    proposal = manual.preview(evidence, baseline).proposal
    assert proposal.before == proposal.after
    constraint = proposal.constraint()
    stage, script = constraint.hook()
    assert stage == ('PRE_DETAIL_PLACE_TCL' if kind == 'padding' else 'POST_FLOORPLAN_TCL')
    data = (b'UNITS DISTANCE MICRONS 1000 ;\nDIEAREA ( 0 0 ) ( 2000 2000 ) ;\n'
            b'ROW r site 0 1000 N DO 20 BY 1 STEP 100 0 ;\nCOMPONENTS 1 ;\n'
            b'- u1 cell + PLACED ( 200 200 ) N ;\nEND COMPONENTS\n')
    constraint.check_def(data)
    if kind != 'padding':
        with pytest.raises(ConflictError):
            constraint.check_def(data, final=True)
    if kind in ('move', 'macro'):
        assert f"isBlock] != {int(kind == 'macro')}" in script
        data = data.replace(b'PLACED ( 200 200 )', b'FIXED ( 1200 1000 )')
    elif kind == 'blockage':
        data += b'BLOCKAGES 1 ;\n- PLACEMENT RECT ( 100 100 ) ( 900 900 ) ;\nEND BLOCKAGES\n'
    constraint.check_def(data, final=True)
    with pytest.raises(ValidationError):
        ManualTrial(intent='manual', region=region, placement={**op, 'tcl': 'untrusted'})


def test_scripted_rtl_preview_and_frozen_source_commit(physical_run):
    source = b'module top; wire a; endmodule'
    baseline = baseline_for(physical_run, None, 'top.v')
    evidence = collect_physical_risk(run_id=physical_run.run_id, revision_id='rev1', status='succeeded', report=report())
    response = ('{"summary":"RTL change","items":[{"title":"Edit wire","explanation":"Unused wire",'
                '"next_step":"Run simulation","evidence":[]}],"trial":null,'
                '"rtl_edit":{"original":"wire a;","replacement":"wire b;"}}')
    with pytest.raises(InvalidRequestError):
        review_physical(evidence, 'Edit RTL', env={}, change=True, baseline=baseline, llm=ScriptedLLM([response]))
    preview = review_physical(evidence, 'Edit RTL', env={}, change=True, baseline=baseline,
                              rtl_excerpt=source.decode(), rtl_data=source, llm=ScriptedLLM([response])).rtl_preview
    with pytest.raises(InvalidRequestError):
        RtlPreview.build(baseline, preview.edit, source + source)
    service = Mock()
    service.read.return_value.manifest = {'schema_version': 2}
    file = SimpleNamespace(path='top.v', role='source', artifact=SimpleNamespace(checksum='frozen'))
    service.documents.return_value = (SimpleNamespace(top_module='top', entry_file='top.v', files=[file]), None)
    service.objects.read_ref.return_value = source
    service.derive_patch.return_value.revision.design_revision_id = 'rev2'
    physical_run.params['rtl_ref'] = {'checksum': 'frozen'}
    with pytest.raises(ConflictError):
        derive_physical_rtl(service, Mock(), physical_run, preview.model_copy(update={'checksum': 'wrong'}), 'dev')
    service.derive_patch.assert_not_called()
    assert derive_physical_rtl(service, Mock(), physical_run, preview, 'dev') == 'rev2'
    args = service.derive_patch.call_args.kwargs
    assert args['base_revision_id'] == 'rev1' and args['proposed'] == {'top.v': 'module top; wire b; endmodule'}


def test_missing_report_does_not_create_zero_metrics() -> None:
    evidence = collect_physical_risk(run_id="run1", revision_id="rev1", status="pending", report=None)
    assert not evidence.facts
    assert all(item.state == "unknown" for item in evidence.findings)


def test_ai_rejects_references_to_absent_evidence() -> None:
    evidence = collect_physical_risk(run_id="run1", revision_id="rev1", status="pending", report=None)
    llm = ScriptedLLM(['{"summary":"Review timing","items":[{"title":"Check timing",'
                       '"explanation":"Inspect timing reports","next_step":"Run STA",'
                       '"evidence":["temperature_c"]}]}'])
    with pytest.raises(StructuredOutputError):
        review_physical(evidence, "Check thermal risk", env={}, llm=llm)


def test_ai_preserves_evidence_and_provenance() -> None:
    evidence = collect_physical_risk(run_id="run1", revision_id="rev1", status="succeeded",
                                     report=report(setup_ws_ns=0.5))
    llm = ScriptedLLM(['{"summary":"Review timing","items":[{"title":"Check timing",'
                       '"explanation":"Check the reported corner","next_step":"Run multi-corner STA",'
                       '"evidence":["setup_ws_ns"]}]}'])
    result = review_physical(evidence, "Review timing", env={}, llm=llm)
    assert result.evidence == evidence
    assert result.mode == "scripted"


def test_rtl_is_explicit_and_secret_scanning_applies() -> None:
    evidence = collect_physical_risk(run_id="run1", revision_id="rev1", status="pending", report=None)
    llm = ScriptedLLM(['{"summary":"Inspect RTL","items":[{"title":"Review logic",'
                       '"explanation":"Check switching","next_step":"Measure activity","evidence":[]}]}'])
    result = review_physical(evidence, "Review power", env={}, llm=llm, rtl_excerpt="module top; endmodule")
    assert result.rtl_included
    with pytest.raises(SecretLeakError):
        review_physical(evidence, "Review power", env={}, llm=llm, rtl_excerpt="password=example123456")
