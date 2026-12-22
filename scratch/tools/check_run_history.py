from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from inspect_aster_physical import db,SpaceAdminStore
from app.persistence.orfs_run_store import OrfsRunStore
from app.persistence.identity_store import MySQLDirectory
from app.persistence.identity_directory import IdentityRepository

scope=SpaceAdminStore(db).resolve_workspace(*['local','p-6b93fd734cd9e014','p-6b93fd734cd9e014'])
store=OrfsRunStore(db)
print('AQUILA_SCOPE',scope.scope_key)
for r in store.list_recent(scope=scope,limit=200):
 print('SCOPE_RUN',r.created_at,r.run_id,r.design_id,r.top_module,r.status,r.revision_id)
with db.connection() as c:
 for table in ('platform_orfs_runs','platform_runs','platform_tasks'):
  try:
   rows=db.fetch_all(c,f'SELECT COUNT(*) AS n FROM {table}',())
   print('TABLE_COUNT',table,rows)
  except Exception: pass
 try:
  rows=db.fetch_all(c,'SELECT scope_key, COUNT(*) AS n, MIN(created_at) AS oldest, MAX(created_at) AS newest FROM platform_orfs_runs GROUP BY scope_key ORDER BY newest DESC',())
  for row in rows: print('SCOPE_COUNT',row)
 except Exception as e: print('GROUP_ERROR',type(e).__name__)
