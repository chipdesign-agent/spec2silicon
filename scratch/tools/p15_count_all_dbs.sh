#!/usr/bin/env bash
# 确认「只有 FIFO」是不是数据面真相：列出该实例所有库里 platform_designs 的行数。
set -uo pipefail
name=cda-uni-mysql-772f73a2605c
pw=$(docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' "$name" \
     | sed -n 's/^MYSQL_ROOT_PASSWORD=//p' | head -1)

echo "== 所有含 platform_designs 的库及行数 =="
docker exec "$name" mysql -uroot -p"$pw" -N -B -e "
  SELECT table_schema FROM information_schema.tables
  WHERE table_name='platform_designs';" 2>/dev/null | while read -r db; do
  [ -z "$db" ] && continue
  cnt=$(docker exec "$name" mysql -uroot -p"$pw" -N -B -e \
    "SELECT (SELECT COUNT(*) FROM \`$db\`.platform_designs),
            (SELECT COUNT(*) FROM \`$db\`.platform_unified_revisions),
            (SELECT COUNT(*) FROM \`$db\`.platform_design_revisions);" 2>/dev/null)
  echo "  $db -> designs/unified/legacy = $cnt"
done

echo
echo "== 当前库 designs 的 scope 与可见性字段 =="
docker exec "$name" mysql -uroot -p"$pw" -N -B cda_unified_scratch_772f73a2605c -e "
  SELECT COLUMN_NAME, COLUMN_TYPE FROM information_schema.columns
  WHERE table_schema='cda_unified_scratch_772f73a2605c' AND table_name='platform_designs'
  ORDER BY ORDINAL_POSITION;" 2>/dev/null

echo
echo "== designs 全行（跳过正文）=="
docker exec "$name" mysql -uroot -p"$pw" -B cda_unified_scratch_772f73a2605c -e "
  SELECT design_id, design_key, display_name, created_at
  FROM platform_designs;" 2>/dev/null
