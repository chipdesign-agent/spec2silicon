#!/usr/bin/env bash
# Phase 9 环境探测（只读）：宿主 PATH、镜像清单、镜像 digest。不安装、不启动容器。
set -u
LOG=/home/aw/cda-probe-host.log
: > "$LOG"

echo "== date ==" >> "$LOG"
date -u >> "$LOG" 2>&1

echo "== host binaries ==" >> "$LOG"
for t in yosys sby z3 yices-smt2 boolector bitwuzla boomer yowasp-yosys \
         yowasp-yosys-smtbmc openroad klayout netlistsvg iverilog verilator sv2v slang; do
  if p=$(command -v "$t" 2>/dev/null); then
    printf '%-22s FOUND %s\n' "$t" "$p" >> "$LOG"
  else
    printf '%-22s MISSING\n' "$t" >> "$LOG"
  fi
done

echo "== python module import check ==" >> "$LOG"
python3 - <<'PY' >> "$LOG" 2>&1
import importlib
for m in ("yowasp_yosys", "yowasp_smtbmc", "yowasp_sby", "symbiyosys", "z3"):
    try:
        mod = importlib.import_module(m)
        print(f"{m}: IMPORTED {getattr(mod, '__file__', '')}")
    except Exception as exc:
        print(f"{m}: NOT_AVAILABLE {type(exc).__name__}: {exc}")
PY

echo "== docker images ==" >> "$LOG"
docker images --format '{{.Repository}}:{{.Tag}} {{.ID}} {{.Size}}' >> "$LOG" 2>&1

echo "== docker inspect cda-eda digest ==" >> "$LOG"
docker image inspect cda-eda:6.8 --format '{{index .RepoDigests 0}}' >> "$LOG" 2>&1
docker image inspect cda-eda:6.8 --format '{{.Id}}' >> "$LOG" 2>&1

echo "== PDK_ROOT ==" >> "$LOG"
echo "PDK_ROOT=${PDK_ROOT:-<unset>}" >> "$LOG"

echo "== network probe (pip index reachability, 10s) ==" >> "$LOG"
curl -sS -m 10 -o /dev/null -w 'pypi_http=%{http_code}\n' https://pypi.org/simple/yowasp-sby/ >> "$LOG" 2>&1

echo "PROBE_HOST_DONE"
