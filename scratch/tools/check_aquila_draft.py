from inspect_aster_physical import artifacts,db,SpaceAdminStore
from app.design.asset_revision_service import AssetRevisionService
scope=SpaceAdminStore(db).resolve_workspace("local","p-6b93fd734cd9e014","p-6b93fd734cd9e014")
D="1a5c77364d5c409a9fdf7f60be817bd6"
s=AssetRevisionService(db,artifacts)
state,source=s.drafts.read(scope=scope,design_id=D,kind="source")
design=s.store.get(scope=scope,design_id=D)
print("draft",state.version,"head",design.head_revision_id,"top",source.top_module)
f=next(f for f in source.files if f.path=="rtl/aquila_soc.sv")
rtl=artifacts.read_authoritative_bytes(f.artifact).decode()
pos=rtl.index("always_ff",rtl.index("module aq_frontend"))
print("\n".join(rtl[pos:pos+240].splitlines()))
