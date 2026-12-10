#!/usr/bin/env bash
set -euo pipefail

repo=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
storage=/home/aw/.local/share/chipdesign-agent/storage
backup="$repo/scratch/storage-cold-$(date -u +%Y%m%dT%H%M%SZ)"
image=mysql:8.4@sha256:a81d043930e51745522bd5c430961cf8286f0a23f0a9a2a6e0108f7ea71b0902
compose=(docker compose --env-file "$repo/docker/.env.storage" -f "$repo/docker/storage.compose.yml")

mkdir --mode=700 -- "$backup"
restart_storage() {
  "${compose[@]}" start mysql minio
}
trap restart_storage EXIT

"${compose[@]}" stop mysql minio
for name in cda-storage-mysql cda-storage-minio; do
  running=$(docker inspect --format '{{.State.Running}}' "$name")
  if [[ "$running" != "false" ]]; then
    printf 'storage still running: %s\n' "$name" >&2
    exit 1
  fi
done
docker inspect --format '{{.Name}} {{.State.Status}} {{.Image}}' \
  cda-storage-mysql cda-storage-minio > "$backup/container-state.txt"

docker run --rm --network none --read-only --user 0:0 --entrypoint sh \
  -v "$storage:/source:ro" \
  -v "$repo/scratch:/backup" \
  "$image" -c \
  "tar -C /source --numeric-owner -czf /backup/$(basename "$backup")/mysql-datadir.tar.gz mysql && \
   tar -C /source --numeric-owner -czf /backup/$(basename "$backup")/minio-datadir.tar.gz minio"

(
  cd "$backup"
  sha256sum mysql-datadir.tar.gz minio-datadir.tar.gz > SHA256SUMS
  tar -tzf mysql-datadir.tar.gz > mysql-archive-members.txt
  tar -tzf minio-datadir.tar.gz > minio-archive-members.txt
  sha256sum --check SHA256SUMS
)
sync
printf 'backup=%s\n' "$backup"
du -sh "$backup"
