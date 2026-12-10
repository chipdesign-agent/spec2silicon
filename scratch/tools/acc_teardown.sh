#!/usr/bin/env bash
# Tear down the ONE-TIME isolated acceptance stack only.
# Targets: serve_web(:8100), serve_unified_isolated(:8101), cda-uni-*-b5acce550002 containers.
# MUST NOT touch shared cda-storage-minio. Container volumes are PRESERVED (no -v).
set -u
echo "=== before ==="
docker ps --format '{{.Names}} {{.Status}}'

echo "=== stop web/api servers (graceful) ==="
for pid in 11580 10942; do
  if kill -0 "$pid" 2>/dev/null; then kill -TERM "$pid" 2>/dev/null && echo "SIGTERM -> $pid"; fi
done
sleep 6
ps -eo pid,cmd | grep -iE 'serve_web|serve_unified' | grep -v grep || echo "SERVERS_STOPPED"

echo "=== remove one-time uni containers (volumes preserved) ==="
for c in cda-uni-minio-b5acce550002 cda-uni-mysql-b5acce550002; do
  if docker ps -a --format '{{.Names}}' | grep -qx "$c"; then
    docker rm -f "$c" && echo "removed $c"
  else
    echo "absent $c"
  fi
done

echo "=== after ==="
docker ps --format '{{.Names}} {{.Status}}'
echo "=== shared storage minio must still be up ==="
docker ps --filter 'name=cda-storage-minio' --format '{{.Names}} {{.Status}}'