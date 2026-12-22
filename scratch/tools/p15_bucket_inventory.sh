#!/usr/bin/env bash
# 删桶前的核验：持久库里有没有任何行引用 scratch 桶，以及 40 个桶的实际对象数。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 2

mpw=$(docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' cda-storage-minio | sed -n 's/^MINIO_ROOT_PASSWORD=//p' | head -1)
muser=$(docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' cda-storage-minio | sed -n 's/^MINIO_ROOT_USER=//p' | head -1)
spw=$(docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' cda-storage-mysql | sed -n 's/^MYSQL_ROOT_PASSWORD=//p' | head -1)

echo "== artifacts 索引表是否有桶名列 =="
for db in cda_main cda_test; do
  echo "--- $db ---"
  docker exec cda-storage-mysql mysql -uroot -p"$spw" -N -B -e "
    SELECT CONCAT(table_name,'.',column_name) FROM information_schema.columns
    WHERE table_schema='$db' AND (column_name LIKE '%bucket%' OR column_name LIKE '%uri%' OR column_name LIKE '%endpoint%');" 2>/dev/null
done

echo
echo "== 持久库里出现 cda-unified-scratch 字样的行数 =="
for db in cda_main cda_test; do
  n=$(docker exec cda-storage-mysql mysql -uroot -p"$spw" -N -B -e "
    SELECT COUNT(*) FROM \`$db\`.artifacts WHERE object_key LIKE '%unified-scratch%' OR uri LIKE '%unified-scratch%';" 2>/dev/null)
  echo "  $db.artifacts -> ${n:-查询失败（列名不同）}"
done

echo
echo "== MinIO 桶清单（对象数前 45）=="
CDA_MINIO_ENDPOINT=127.0.0.1:9000 CDA_MINIO_ACCESS_KEY="$muser" CDA_MINIO_SECRET_KEY="$mpw" \
  /home/aw/.venvs/cda/bin/python - <<'PY'
import os
from minio import Minio
client = Minio(os.environ["CDA_MINIO_ENDPOINT"], access_key=os.environ["CDA_MINIO_ACCESS_KEY"],
              secret_key=os.environ["CDA_MINIO_SECRET_KEY"], secure=False)
scratch, keep = [], []
for b in client.list_buckets():
    (scratch if b.name.startswith("cda-unified-scratch-") else keep).append(b.name)
print(f"  保留桶: {sorted(keep)}")
print(f"  scratch 桶数量: {len(scratch)}")
total = 0
for name in sorted(scratch):
    try:
        n = sum(1 for _ in client.list_objects(name, recursive=True))
    except Exception as exc:  # noqa: BLE001
        n = f"读取失败 {type(exc).__name__}"
    total += n if isinstance(n, int) else 0
    print(f"    {name}: {n} 个对象")
print(f"  scratch 对象合计: {total}")
PY
