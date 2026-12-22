#!/usr/bin/env bash
# Phase 9 第 17 段：YosysHQ 官方镜像里 slang 是否以可载入插件形式存在。
# 只用 docker pull（授权范围内），不用 curl/wget。
LOG=/home/aw/cda-yosyshq-images.log
: > "$LOG"
for IMG in yosyshq/sby yosyshq/yosys; do
  echo "===== pull $IMG:latest =====" >> "$LOG"
  docker pull "$IMG:latest" >> "$LOG" 2>&1
  echo "pull_exit=$?" >> "$LOG"
done
echo "===== image sizes =====" >> "$LOG"
docker images --format '{{.Repository}}:{{.Tag}} {{.Size}}' >> "$LOG" 2>&1

for IMG in yosyshq/sby:latest yosyshq/yosys:latest; do
  docker image inspect "$IMG" >/dev/null 2>&1 || continue
  echo "===== inspect $IMG =====" >> "$LOG"
  docker run --rm --entrypoint bash "$IMG" -c '
    echo "-- uname --"; uname -m
    echo "-- PATH bins --"; for b in yosys sby z3 yosys-smtbmc yices-smt2 bitwuzla boolector; do printf "%s=%s\n" "$b" "$(command -v $b || echo MISSING)"; done
    echo "-- yosys -V --"; yosys -V 2>&1
    echo "-- sby --version --"; sby --version 2>&1
    echo "-- z3 --version --"; z3 --version 2>&1
    echo "-- find slang.so --"; find / -name "slang*.so" -not -path "*/proc/*" 2>/dev/null | head -10
    echo "-- plugins dirs --"; for d in /usr/local/oss-cad-suite/share/yosys/plugins /usr/local/share/yosys/plugins /opt/oss-cad-suite/share/yosys/plugins; do echo "$d:"; ls -1 "$d" 2>&1 | head -5; done
    echo "-- yosys -m slang -p help read_slang --"; yosys -m slang -p "help read_slang" 2>&1 | tail -12; echo "rc=${PIPESTATUS[0]}"
    echo "-- yosys -p help read_slang (builtin?) --"; yosys -Q -T -p "help read_slang" 2>&1 | tail -6; echo "rc=${PIPESTATUS[0]}"
  ' >> "$LOG" 2>&1
  echo "run_exit=$?" >> "$LOG"
done
echo "IMAGES_DONE" >> "$LOG"
tail -80 /home/aw/cda-yosyshq-images.log
