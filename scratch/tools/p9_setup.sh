#!/usr/bin/env bash
# Phase 9 工具链获取（用户授权：安装无需人工授权的依赖 / 拉取公开源）。
# 只写入 /home/aw 下的独立目录，不触碰项目 .venv、不用 sudo、不改系统 PATH。
set -u
LOG=/home/aw/cda-formal-setup.log
: > "$LOG"
VENV=/home/aw/cda-formal-venv
SBY_SRC=/home/aw/cda-sby-src

echo "== date ==" >> "$LOG"
date -u >> "$LOG" 2>&1

echo "== uv pip install into isolated venv ==" >> "$LOG"
/home/aw/.local/bin/uv venv "$VENV" --python 3.12 >> "$LOG" 2>&1
echo "venv_exit=$?" >> "$LOG"
/home/aw/.local/bin/uv pip install --python "$VENV/bin/python" \
  yowasp-yosys z3-solver >> "$LOG" 2>&1
echo "pip_exit=$?" >> "$LOG"

echo "== venv bin contents ==" >> "$LOG"
ls "$VENV/bin" >> "$LOG" 2>&1

echo "== git clone official SymbiYosys (shallow) ==" >> "$LOG"
if [ -d "$SBY_SRC/.git" ]; then
  echo "already cloned, refreshing" >> "$LOG"
  git -C "$SBY_SRC" fetch --depth 1 origin >> "$LOG" 2>&1
else
  git clone --depth 1 https://github.com/YosysHQ/sby "$SBY_SRC" >> "$LOG" 2>&1
fi
echo "git_exit=$?" >> "$LOG"
git -C "$SBY_SRC" log -1 --format='commit=%H%nsubject=%s%ndate=%cI' >> "$LOG" 2>&1
git -C "$SBY_SRC" describe --tags >> "$LOG" 2>&1
echo "== sby repo layout ==" >> "$LOG"
ls "$SBY_SRC" >> "$LOG" 2>&1
ls "$SBY_SRC/src" 2>> "$LOG" >> "$LOG"
echo "== sby entry points / pyproject ==" >> "$LOG"
[ -f "$SBY_SRC/pyproject.toml" ] && cat "$SBY_SRC/pyproject.toml" >> "$LOG" 2>&1
echo "== grep yowasp support in sby ==" >> "$LOG"
grep -rn "yowasp" "$SBY_SRC" --include='*.py' --include='*.rst' --include='*.md' \
  | head -30 >> "$LOG" 2>&1
echo "== grep tool-name override options ==" >> "$LOG"
grep -rn -- "--yosys\|'yosys'\|add_argument" "$SBY_SRC/src/sby/cmdline.py" 2>/dev/null | head -40 >> "$LOG" 2>&1
grep -rn "add_argument" "$SBY_SRC" --include='*.py' 2>/dev/null | grep -i "yosys\|smtbmc\|abc" | head -20 >> "$LOG" 2>&1

echo "FORMAL_SETUP_DONE"
