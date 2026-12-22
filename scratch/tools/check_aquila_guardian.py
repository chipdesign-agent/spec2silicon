from inspect_aster_physical import db, SpaceAdminStore
from app.events.store import EventStore
from app.persistence.orfs_run_store import OrfsRunStore
from app.tools.eda.orfs_manager import OrfsRunManager
scope=SpaceAdminStore(db).resolve_workspace("local","p-6b93fd734cd9e014","p-6b93fd734cd9e014")
run=OrfsRunStore(db).list_recent(scope=scope,design_id="1a5c77364d5c409a9fdf7f60be817bd6",limit=1)[0]
print("RUN",run.run_id,run.status,run.reason)
with db.connection() as c:
 rows=db.fetch_all(c,"SELECT kind,payload_json,created_at FROM platform_run_events WHERE scope_key=%s AND run_id=%s AND kind IN ('resource_sample','resource_issue') ORDER BY event_id DESC LIMIT 5",(scope.scope_key,run.run_id))
for row in rows: print(row)
