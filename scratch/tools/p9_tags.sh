#!/usr/bin/env bash
# sby 可用发布 tag + orfs 镜像内 apt/z3/python 可行性。
LOG=/home/aw/cda-sby-tags.log
: > "$LOG"
echo "== sby tags (sort -V, last 20) ==" >> "$LOG"
git ls-remote --tags https://github.com/YosysHQ/sby 2>&1 \
  | sed -n 's|.*refs/tags/||p' | grep -v '\^{}' | sort -V | tail -20 >> "$LOG"

echo "== sby tags starting with v ==" >> "$LOG"
git ls-remote --tags https://github.com/YosysHQ/sby 2>&1 \
  | sed -n 's|.*refs/tags/||p' | grep -v '\^{}' | grep '^v' | sort -V | tail -10 >> "$LOG"

echo "== orfs image: apt z3 + system python ==" >> "$LOG"
docker run --rm --entrypoint bash openroad/orfs:latest -c '
  echo "-- /usr/bin/python3 --"; /usr/bin/python3 -V 2>&1
  echo "-- apt policy z3 --"; apt-cache policy z3 2>&1 | head -6
  echo "-- apt policy python3-venv --"; apt-cache policy python3-venv 2>&1 | head -4
  echo "-- ls /etc/apt/sources.list.d --"; ls /etc/apt/sources.list.d 2>&1 | head
' >> "$LOG" 2>&1
echo "TAGS_DONE"
