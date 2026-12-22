#!/usr/bin/env bash
# 新镜像内自检：sby 版本与来源、plugin -i slang 的真实反应、完整构建日志留证。
LOG=/home/aw/cda-formal-image-check.log
: > "$LOG"
echo "== pinned commit / tags ==" >> "$LOG"
docker run --rm --entrypoint bash cda-eda:formal -c '
  echo "PINNED_COMMIT=$(cat /opt/sby/PINNED_COMMIT)"
  git -C /opt/sby describe --tags 2>&1
  cat /opt/sby/.gittag 2>&1
  echo "== sby --version =="; sby --version; echo "exit=$?"
  echo "== which sby/yosys/z3 =="; command -v sby yosys z3 yosys-smtbmc
  echo "== plugin -i slang =="; yosys -Q -T -p "plugin -i slang" 2>&1 | tail -3; echo "rc=${PIPESTATUS[0]}"
  echo "== builtin read_slang =="; yosys -Q -T -p "read_slang" 2>&1 | tail -3; echo "rc=${PIPESTATUS[0]}"
' >> "$LOG" 2>&1
echo "== image id / size ==" >> "$LOG"
docker image inspect cda-eda:formal --format '{{.Id}} {{.Size}}' >> "$LOG" 2>&1
echo "IMGCHK_DONE"
