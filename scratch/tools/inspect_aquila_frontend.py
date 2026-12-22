from inspect_aster_physical import artifacts, db, SpaceAdminStore
from app.persistence.orfs_run_store import OrfsRunStore
from app.models.artifacts import ArtifactRef
scope=SpaceAdminStore(db).resolve_workspace("local","p-6b93fd734cd9e014","p-6b93fd734cd9e014")
r=OrfsRunStore(db).list_recent(scope=scope,design_id="1a5c77364d5c409a9fdf7f60be817bd6",limit=1)[0]
rtl=artifacts.read_authoritative_bytes(ArtifactRef.model_validate(r.params["rtl_ref"])).decode("utf-8","replace")
lines=rtl.splitlines()
for a,b in ((150,200),(210,250)):
 print("RTL",a,b)
 for i in range(a,min(b,len(lines))): print(i+1,lines[i])
log=artifacts.read_authoritative_bytes(r.report.artifacts["orfs_synth_execution"]).decode("utf-8","replace")
for line in log.splitlines():
 if "unmapped internal cell" in line or "ABC RESULTS" in line or "dfflibmap" in line or "Found 960" in line: print(line[:320])
