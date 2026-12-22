"""Create a new Aquila draft with a Sky130-mappable synchronous PC reset."""
from datetime import UTC,datetime
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from inspect_aster_physical import db,artifacts,SpaceAdminStore
from app.design.asset_revision_service import AssetRevisionService
from app.design.revision_assets import AssetCommitRequest
from app.security.auth_mode import AuthMode,local_subject

D='1a5c77364d5c409a9fdf7f60be817bd6'
scope=SpaceAdminStore(db).resolve_workspace('local','p-6b93fd734cd9e014','p-6b93fd734cd9e014')
s=AssetRevisionService(db,artifacts)
state,source=s.drafts.read(scope=scope,design_id=D,kind='source')
assert state.version==4 and source.top_module=='aquila_soc'
design=s.store.get(scope=scope,design_id=D)
assert design.head_revision_id=='e01430369159473094edbe141f3501af'
f=next(f for f in source.files if f.path=='rtl/aquila_soc.sv')
rtl=artifacts.read_authoritative_bytes(f.artifact).decode('utf-8')
needle='always_ff @(posedge clk) begin\n    if (!rst_n) begin pc_q <= boot_addr; fetch_sequence <= \'0; end'
assert rtl.count(needle)==1
gstate,_=s.drafts.read(scope=scope,design_id=D,kind='structure')
req=AssetCommitRequest.model_validate({'source_version':state.version,'source_checksum':state.prepared.checksum,
 'structure_version':gstate.version,'structure_checksum':gstate.prepared.checksum,'message':'Map Aquila PC reset logic to Sky130 synchronous DFFs'})
result=s.commit(scope=scope,design_id=D,request=req,idempotency_key='aquila-pc-sync-r3',
 actor=local_subject(AuthMode.LOCAL_TOKEN),now=datetime.now(UTC))
print('source_version',state.version,'revision',result.revision.design_revision_id,'seq',result.revision.seq)
print('rtl_sha256',f.artifact.checksum,'pc_reset=synchronous')
