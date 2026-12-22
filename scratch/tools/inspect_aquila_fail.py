from inspect_aster_physical import artifacts, db, SpaceAdminStore
from app.persistence.orfs_run_store import OrfsRunStore
import json,re
scope=SpaceAdminStore(db).resolve_workspace("local","p-6b93fd734cd9e014","p-6b93fd734cd9e014")
r=OrfsRunStore(db).list_recent(scope=scope,design_id="1a5c77364d5c409a9fdf7f60be817bd6",limit=1)[0]
print("RUN",r.run_id,r.revision_id,r.status,r.reason)
for name,ref in r.report.artifacts.items():
 if not (name.endswith("_execution") or name=="aquila_soc.sv"): continue
 data=artifacts.read_authoritative_bytes(ref).decode("utf-8","replace")
 if name=="aquila_soc.sv":
  for i,line in enumerate(data.splitlines(),1):
   if "pc_q" in line or "always_ff @(posedge clk or negedge rst_n)" in line:
    print("RTL",i,line[:220])
 elif name=="orfs_synth_execution":
  lines=data.splitlines()
  for i,line in enumerate(lines):
   if "unmapped internal cell" in line or "check -assert" in line or "synth" in line and ("abc" in line.lower() or "dff" in line.lower()):
    print("LOG",i,"\n".join(lines[max(0,i-3):i+2])[:1100])
