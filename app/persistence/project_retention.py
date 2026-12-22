"""以项目行作为提交任务和变更生命周期的共同事务锁。"""
from typing import Any

from app.errors import ConflictError, ResourceNotFoundError
from app.persistence.platform_db import PlatformDatabase
from app.security.scope import ResourceScope


WHERE = 'tenant_id=%s AND project_id=%s'
TRANSITIONS = {'active': {'archived', 'trash'}, 'archived': {'active', 'trash'}, 'trash': {'active'}}


def lock_project(db: PlatformDatabase, conn: Any, scope: ResourceScope) -> dict[str, Any]:
    key = (scope.tenant, scope.project)
    if not db.fetch_one(conn, 'SELECT project_id FROM platform_projects WHERE ' + WHERE + ' FOR UPDATE', key):
        raise ResourceNotFoundError('项目不存在')
    return db.fetch_one(conn, 'SELECT state,revision FROM platform_project_retention WHERE ' + WHERE +
                        ' FOR UPDATE', key) or {'state': 'active', 'revision': 0}


def require_active(db: PlatformDatabase, conn: Any, scope: ResourceScope) -> None:
    if lock_project(db, conn, scope)['state'] != 'active':
        raise ConflictError('项目已归档或移入回收站')


def change_state(db: PlatformDatabase, scope: ResourceScope, actor: str, target: str, revision: int) -> None:
    key = (scope.tenant, scope.project)
    with db.transaction() as conn:
        current = lock_project(db, conn, scope)
        if current['revision'] != revision or target not in TRANSITIONS[current['state']]:
            raise ConflictError('项目状态已变化，请刷新')
        if target != 'active':
            for table, column in (('platform_jobs', 'finished_at'), ('platform_unified_runs', 'finished_at'),
                                  ('platform_resource_leases', 'released_at'), ('platform_executions', 'finished_at')):
                if db.fetch_one(conn, f'SELECT 1 AS busy FROM {table} WHERE {column} IS NULL '
                                'AND LEFT(scope_key,CHAR_LENGTH(%s))=%s LIMIT 1 FOR UPDATE',
                                (scope.scope_key, scope.scope_key)):
                    raise ConflictError('项目仍有未结束的任务或资源租约')
        params = (*key, revision + 1, target)
        db.execute(conn, 'INSERT INTO platform_project_retention (tenant_id,project_id,revision,state,changed_at) '
                   'VALUES (%s,%s,%s,%s,UTC_TIMESTAMP(6)) ON DUPLICATE KEY UPDATE revision=VALUES(revision),'
                   'state=VALUES(state),changed_at=VALUES(changed_at)', params)
        db.execute(conn, 'INSERT INTO platform_project_transitions (tenant_id,project_id,revision,state,actor,changed_at) '
                   'VALUES (%s,%s,%s,%s,%s,UTC_TIMESTAMP(6))', (*params, actor))


def inventory(db: PlatformDatabase, scope: ResourceScope) -> list[dict[str, Any]]:
    args = (scope.tenant,) if not scope.project else (scope.tenant, scope.project)
    sql = """SELECT p.tenant_id,p.project_id,p.display_name,COALESCE(r.state,'active') AS state,
                    COALESCE(r.revision,0) AS revision,r.changed_at,
                    (SELECT COUNT(*) FROM platform_jobs j WHERE j.tenant_id=p.tenant_id
                     AND j.project_id=p.project_id AND j.finished_at IS NULL) AS pending_jobs,
                    (SELECT COUNT(*) FROM platform_resource_leases l WHERE l.released_at IS NULL
                     AND SUBSTRING_INDEX(l.scope_key,'/',2)=CONCAT(p.tenant_id,'/',p.project_id)) AS leases
             FROM platform_projects p LEFT JOIN platform_project_retention r USING(tenant_id,project_id)
             WHERE p.tenant_id=%s"""
    if scope.project:
        sql += ' AND p.project_id=%s'
    with db.connection() as conn:
        return list(db.fetch_all(conn, sql + ' ORDER BY p.project_id', args))
