#!/usr/bin/env bash
# 那条 FIFO 设计属于哪个空间、谁建的、有没有归档；版本表完整一行。
set -uo pipefail
name=cda-uni-mysql-772f73a2605c
pw=$(docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' "$name" \
     | sed -n 's/^MYSQL_ROOT_PASSWORD=//p' | head -1)

echo "== platform_designs =="
docker exec "$name" mysql -uroot -p"$pw" -B cda_unified_scratch_772f73a2605c -e "
  SELECT design_id, scope_key, tenant_id, project_id, workspace_id,
         owner_subject, created_by, status, source, archived_at, head_seq
  FROM platform_designs;" 2>/dev/null

echo
echo "== platform_unified_revisions =="
docker exec "$name" mysql -uroot -p"$pw" -B cda_unified_scratch_772f73a2605c -e "
  SELECT design_revision_id, design_id, seq, top_module, created_at
  FROM platform_unified_revisions;" 2>/dev/null

echo
echo "== 其他表行数（跑过多少 run / 项目） =="
docker exec "$name" mysql -uroot -p"$pw" -N -B cda_unified_scratch_772f73a2605c -e "
  SELECT 'platform_designs', COUNT(*) FROM platform_designs
  UNION ALL SELECT 'platform_unified_revisions', COUNT(*) FROM platform_unified_revisions
  UNION ALL SELECT 'platform_runs', COUNT(*) FROM platform_runs
  UNION ALL SELECT 'platform_projects', COUNT(*) FROM platform_projects;" 2>/dev/null
