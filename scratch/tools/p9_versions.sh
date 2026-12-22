#!/usr/bin/env bash
# Phase 9 版本取证：venv 内 yowasp 套件与 z3 的真实输出（含退出码）。
LOG=/home/aw/cda-formal-versions.log
: > "$LOG"
VENV=/home/aw/cda-formal-venv
export PATH="$VENV/bin:$PATH"

run() {
  echo "\$ $*" >> "$LOG"
  "$@" >> "$LOG" 2>&1
  echo "exit=$?" >> "$LOG"
  echo >> "$LOG"
}

run yowasp-yosys -V
run yowasp-sby --version
run yowasp-yosys-smtbmc --help
run z3 --version
run python -c "import z3; print('z3 python', z3.get_version_string())"
echo "== yowasp-sby is which file ==" >> "$LOG"
ls -l "$VENV/bin/yowasp-sby" >> "$LOG" 2>&1
head -5 "$VENV/bin/yowasp-sby" >> "$LOG" 2>&1
echo "== yowasp-sby cmdline help ==" >> "$LOG"
yowasp-sby --help >> "$LOG" 2>&1
echo "help_exit=$?" >> "$LOG"
echo "== does yowasp-sby bundle sbysrc? ==" >> "$LOG"
$VENV/bin/python - <<'PY' >> "$LOG" 2>&1
import importlib.util, pathlib
for mod in ("sby", "sby_cmdline", "smtbmc"):
    spec = importlib.util.find_spec(mod)
    print(mod, "->", spec.origin if spec and spec.origin else spec)
import yowasp_yosys
print("yowasp_yosys pkg:", pathlib.Path(yowasp_yosys.__file__).parent)
print("files:", sorted(p.name for p in pathlib.Path(yowasp_yosys.__file__).parent.iterdir())[:40])
PY
echo "VERSIONS_DONE"
