#!/usr/bin/env bash
set -euo pipefail

repo=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
backup="$repo/scratch/mysql-pre-recovery-$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -- "$backup"
docker run --rm --network none --read-only --user 0:0 --entrypoint sh \
  -v /home/aw/.local/share/chipdesign-agent/storage:/source:ro \
  -v "$repo/scratch:/backup" \
  mysql:8.4@sha256:a81d043930e51745522bd5c430961cf8286f0a23f0a9a2a6e0108f7ea71b0902 \
  -c "tar -C /source --numeric-owner -czf /backup/$(basename "$backup")/mysql-datadir.tar.gz mysql"
sha256sum "$backup/mysql-datadir.tar.gz" > "$backup/SHA256SUMS"
tar -tzf "$backup/mysql-datadir.tar.gz" > "$backup/archive-members.txt"
printf 'backup=%s\n' "$backup"
du -sh "$backup"
