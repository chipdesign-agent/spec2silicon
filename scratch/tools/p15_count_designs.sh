#!/usr/bin/env bash
# 回答「为什么只有 FIFO / r1」：当前隔离库有几条设计/版本，旧数据在哪个实例里。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 2

echo "== 在跑的 MySQL 实例 =="
docker ps --format '{{.Names}}\t{{.Image}}\t{{.Ports}}' | grep -i mysql

echo
echo "== 各实例的设计/版本行数（只读 COUNT，不读内容）=="
for name in $(docker ps --format '{{.Names}}' | grep -i mysql); do
  pw=$(docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' "$name" \
       | sed -n 's/^MYSQL_ROOT_PASSWORD=//p' | head -1)
  [ -z "$pw" ] && { echo "  $name: 无 root 口令环境变量，跳过"; continue; }
  for db in cda_test cda_main cda_unified_scratch_772f73a2605c; do
    out=$(docker exec "$name" mysql -uroot -p"$pw" -N -B -e "
      SELECT CONCAT(
        (SELECT COUNT(*) FROM \`$db\`.platform_designs), ' designs / ',
        (SELECT COUNT(*) FROM \`$db\`.platform_unified_revisions), ' revisions ',
        '(unified) / ',
        (SELECT COUNT(*) FROM \`$db\`.platform_design_revisions), ' revisions (legacy)'
      );" 2>/dev/null | head -1)
    [ -n "$out" ] && echo "  $name [$db] -> $out"
  done
done

echo
echo "== 当前隔离库里的设计清单 =="
docker exec cda-uni-mysql-772f73a2605c sh -c \
  'mysql -uroot -p"$MYSQL_ROOT_PASSWORD" -N -B cda_unified_scratch_772f73a2605c \
   -e "SELECT design_id, design_key, display_name FROM platform_designs; \
       SELECT design_revision_id, seq, top_module FROM platform_unified_revisions;"' 2>&1 | grep -v 'Using a password'
