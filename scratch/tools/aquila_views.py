"""Archive derived 3D files next to the immutable Aquila design. Never update drafts."""
from pathlib import Path
from hashlib import sha256
import sys
import json
from inspect_aster_physical import db, artifacts, SpaceAdminStore, OrfsRunStore, ROOT
from app.design.asset_revision_service import AssetRevisionService
from app.design.service import design_namespace
from app.models.enums import ArtifactKind
from app.models.artifacts import ArtifactRef

P = 'p-6b93fd734cd9e014'
D = '1a5c77364d5c409a9fdf7f60be817bd6'
def digest(data: bytes) -> str:
    return 'sha256:' + sha256(data).hexdigest()
scope = SpaceAdminStore(db).resolve_workspace('local', P, P)
service = AssetRevisionService(db, artifacts)
runs = OrfsRunStore(db).list_recent(scope=scope, design_id=D)
for run in ([] if len(sys.argv) > 1 and sys.argv[1] == 'retry' else runs):
    print(run.run_id, run.revision_id, run.top_module, run.status, run.reason, run.params.get('timeout_s'))
    if run.report:
        print(run.report.status, run.report.reason, list(run.report.artifacts))
        if run.status == 'failed':
            for name, ref in run.report.artifacts.items():
                if name.endswith('_execution'):
                    log = artifacts.read_authoritative_bytes(ref).decode().replace('\\n','\n')
                    if run.revision_id != 'e4074c5a19064486b820ea9a93e5a9ea': print('TAIL',log[-2200:])
                    print([l[:190] for l in log.splitlines() if any(k in l.lower() for k in ('killed','error','signal 9','137]','unmapped internal cell','multiple conflicting','has no driver','unsupported'))][-12:])
run = next(r for r in runs if r.run_id.startswith('75661e9f'))
assert run.design_id == D and run.top_module == 'aquila_soc'
for r in runs:
 if r.revision_id=='e01430369159473094edbe141f3501af':
    rr=artifacts.read_authoritative_bytes(ArtifactRef.model_validate(r.params['rtl_ref']))
    print('R2_RUN_RTL',len(rr),digest(rr),b'always_ff @(posedge clk or negedge rst_n)' in rr,b'always_ff @(posedge clk) begin' in rr)
out = ROOT / 'scratch' / 'aquila-1a5c7736-views'
def save(path: Path, data: bytes) -> None:
    if path.exists():
        assert path.read_bytes() == data
    else:
        with path.open('xb') as f:
            f.write(data)
if len(sys.argv)==1:
    sys.exit(0)
snap = service.read(scope=scope, design_id=D, revision_id=run.revision_id)
print(snap.revision.seq, snap.source_ref.version, snap.structure_ref.version, snap.structure_ref.checksum)
assert snap.structure_ref.checksum == snap.structure.document_checksum == 'sha256:01479b771e240d4c10889cdb621ddb66c2b3db003cf682e70ff7ae9a2554823b'
assert snap.structure.semantic_checksum == 'sha256:826f3dd69f01a4c992a9646426457c4135cb11804e23a14fd4c13e9c667b6e07'
assert len(snap.structure.blocks)==826 and len(snap.structure.nets)==1380
rtl = snap.source.files[0].artifact
assert rtl.run_id == design_namespace(D)
out.mkdir(exist_ok=True)
meta = dict(design_id=D,scope=scope.scope_key,revision_id=run.revision_id,top=run.top_module,
            structure_sha256=snap.structure_ref.checksum,rtl_sha256=rtl.checksum)
save(out/'origin.json',json.dumps(meta,indent=2).encode())
save(out/'aquila_soc.sv',artifacts.read_authoritative_bytes(rtl))
save(out/'structure.json',snap.structure.model_dump_json(by_alias=True).encode())
print(meta)
if sys.argv[1]=='archive':
    from app.models.enums import ArtifactKind
    for filename,kind in [('aquila_soc.glb',ArtifactKind.REPORT),('aquila_soc.glb.json',ArtifactKind.REPORT)]:
        data=(out/filename).read_bytes()
        ref=artifacts.put_bytes(run_id=design_namespace(D),name='view_'+filename.replace('.','_'),
            data=data,kind=kind,media_type='model/gltf-binary' if filename.endswith('.glb') else 'application/json',
            filename=filename)
        persisted=artifacts.read_authoritative_bytes(ref)
        assert persisted==data and ref.checksum==digest(data)
        print(filename,ref.uri if hasattr(ref,'uri') else ref.model_dump(mode='json'),ref.checksum,len(persisted))
if sys.argv[1]=='retry':
    import os
    from uuid import uuid4
    from app.security.auth_mode import AuthMode
    from app.security.execution_authorization import ExecutionAuthorizationGate
    from app.events.store import EventStore
    from app.tools.eda.orfs_manager import OrfsRunManager, _default_runner_factory
    latest = next(r for r in runs if r.run_id == 'be79cb3faa3a492ea8fa443324f0fcdb')
    assert latest.design_id == D and latest.status == 'failed' and latest.top_module == 'aquila_soc'
    fixed = service.read(scope=scope, design_id=D, revision_id='71e6d911e2ca44a683baed9a6fc8420e')
    fixed_rtl = next(f for f in fixed.source.files if f.path == 'rtl/aquila_soc.sv')
    fixed_bytes = artifacts.read_authoritative_bytes(fixed_rtl.artifact)
    assert fixed_rtl.file_digest == fixed_rtl.artifact.checksum
    assert b'always_ff @(posedge clk) begin\n    if (!rst_n) begin pc_q <= boot_addr;' in fixed_bytes
    os.environ.update(EDA_ISOLATION="docker", EDA_REQUIRE_DOCKER="1",
                      EDA_DOCKER_IMAGE="cda-eda:phase12-orfs", CDA_RESOURCE_PROFILE="large",
                      EDA_DOCKER_CPUS="6", EDA_DOCKER_MEMORY="25088m",
                      CDA_WORK_DIR=str(out / "work"))
    manager = OrfsRunManager(store=OrfsRunStore(db),artifacts=artifacts,
        runner_factory=_default_runner_factory(artifacts),autostart=False,max_inflight=1,
        events=EventStore(db),
        execution_gate=ExecutionAuthorizationGate(db,mode=AuthMode("local_token")))
    rid = uuid4().hex
    manager.submit(scope=scope,run_id=rid,design_id=D,revision_id=fixed.revision.design_revision_id,
        rtl_path=fixed.source.files[0].path, requested_by=latest.requested_by,
        authorization=latest.params['authorization'],rtl_source=fixed_bytes,
        top=latest.top_module,platform='sky130hd',clock_port='clk',clock_period_ns=20,
        core_utilization=40,timeout_s=3600)
    print("Started",rid,flush=True)
    manager.drain()
    result = OrfsRunStore(db).get(scope=scope,run_id=rid)
    print(result.status,result.reason)
