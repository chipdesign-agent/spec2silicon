#!/usr/bin/env bash
# 探测 WSL Ubuntu 侧环境（只读）
# 用法： wsl -d Ubuntu -e bash -lc "bash /mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scripts/probe_env_wsl.sh"
set -u

echo "=== distro ==="
. /etc/os-release 2>/dev/null || true
echo "pretty   ${PRETTY_NAME:-unknown}"
echo "kernel   $(uname -r)"
echo "arch     $(dpkg --print-architecture 2>/dev/null || uname -m)"

echo
echo "=== toolchain ==="
for t in python3 pip3 pip uv make gcc g++ clang verilator iverilog yosys gtkwave git docker; do
    p=$(command -v "$t" 2>/dev/null)
    if [ -n "$p" ]; then printf '%-10s %s\n' "$t" "$p"; else printf '%-10s MISSING\n' "$t"; fi
done

echo
echo "=== python detail ==="
python3 --version 2>&1
python3 -m pip --version 2>&1 | head -1
python3 -c "import ensurepip, venv; print('ensurepip+venv OK')" 2>&1 | tail -1

echo
echo "=== tool versions (if installed) ==="
command -v verilator >/dev/null 2>&1 && verilator --version 2>&1
command -v iverilog  >/dev/null 2>&1 && iverilog -V 2>&1 | head -1
command -v yosys     >/dev/null 2>&1 && yosys -V 2>&1 | head -1

echo
echo "=== sudo ==="
if sudo -n true 2>/dev/null; then echo "passwordless sudo: YES"; else echo "passwordless sudo: NO (a password is required)"; fi

echo
echo "=== apt verilator candidate ==="
apt-cache policy verilator 2>/dev/null | head -4

echo
echo "=== resources ==="
df -h / | tail -1

echo
echo "=== network (conda-forge) ==="
if command -v curl >/dev/null 2>&1; then
    curl -sS -o /dev/null -w 'conda-forge HTTP %{http_code}\n' --max-time 20 \
        https://conda.anaconda.org/conda-forge/linux-64/repodata.json 2>&1 | tail -1
else
    echo "curl MISSING"
fi

echo
echo "=== conda env already present? ==="
[ -d "$HOME/.local/eda" ] && echo "~/.local/eda EXISTS" || echo "~/.local/eda MISSING"
