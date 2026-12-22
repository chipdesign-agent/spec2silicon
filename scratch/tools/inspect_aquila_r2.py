from pathlib import Path
import sys,json
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from inspect_aster_physical import db,artifacts,SpaceAdminStore
from app.persistence.orfs_run_store import OrfsRunStore
from app.models.artifacts import ArtifactRef
from app.design.asset_revision_service import AssetRevisionService

D='1a5c77364d5c409a9fdf7f60be817bd6'
scope=SpaceAdminStore(db).resolve_workspace('local','p-6b93fd734cd9e014','p-6b93fd734cd9e014')
runs=OrfsRunStore(db).list_recent(scope=scope,design_id=D,limit=10)
r=next(x for x in runs if x.revision_id=='e01430369159473094edbe141f3501af')
print('RUN',r.run_id,r.revision_id,r.params.get('rtl_path'),r.params.get('rtl_ref'))
ref=ArtifactRef.model_validate(r.params['rtl_ref'])
rtl=artifacts.read_authoritative_bytes(ref).decode()
start=rtl.index('module aq_frontend')
print('RTL FRONTEND\n'+'\n'.join(rtl[start:rtl.index('endmodule',start)].splitlines()))
for name,ref in r.report.artifacts.items():
 data=artifacts.read_authoritative_bytes(ref)
 print('ART',name,len(data),ref.checksum)
 if name=='request': print(data.decode()[:2500])
 if name.endswith('_execution'):
  log=data.decode()
  lines=log.splitlines()
  hits=[i for i,line in enumerate(lines) if 'pc_q' in line or 'ALDFFE' in line or 'ERROR:' in line]
  for i in hits[:8]: print('LOG',*lines[max(0,i-1):i+2],sep='\n')
service=AssetRevisionService(db,artifacts)
snap=service.read(scope=scope,design_id=D,revision_id=r.revision_id)
f=snap.source.files[0]
print('REVISION_SOURCE',snap.revision.seq,f.file_digest,artifacts.read_authoritative_bytes(f.artifact).decode()[rtl.index('module aq_frontend'):rtl.index('endmodule',rtl.index('module aq_frontend'))])
