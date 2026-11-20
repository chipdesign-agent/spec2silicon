#!/usr/bin/env bash
# 在 WSL Ubuntu 内安装 EDA 链（免 sudo、免系统包）
#
# 背景（本机实测，2026-11-12）：
#   * micro.mamba.pm 被墙（OpenSSL SSL_ERROR_SYSCALL），官方 micromamba 引导脚本不可用；
#   * 系统缺 bzip2，conda 的 .tar.bz2 无法用 tar -xj 解开；
#   * USTC 镜像的 conda-forge 与 PyPI 可用（HTTP 206）。
# 因此：从 USTC 取 micromamba conda 包 → 用 Python 的 bz2 模块解包 → 建独立前缀环境。
#
# 用法：
#   wsl -d Ubuntu -e bash /mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scripts/bootstrap_eda.sh
#
# 可用环境变量覆盖：ENV_PREFIX / MAMBA_ROOT / VERILATOR_VERSION / PY_VERSION / COCOTB_VERSION
set -euo pipefail

ENV_PREFIX="${ENV_PREFIX:-$HOME/.local/eda}"
MAMBA_ROOT="${MAMBA_ROOT:-$HOME/.local/micromamba}"
MICROMAMBA_PKG="${MICROMAMBA_PKG:-micromamba-2.9.0-0.tar.bz2}"
# 注意：conda 会把 5.036 归一化成 5.36 而求解失败，因此直接用 COMPAT.md §3 锁定的 5.050
VERILATOR_VERSION="${VERILATOR_VERSION:-5.050}"
PY_VERSION="${PY_VERSION:-3.12}"
COCOTB_VERSION="${COCOTB_VERSION:-2.1.0}"
# USTC 对单个 .tar.bz2 返回 403，TUNA/NJU 实测 206；按顺序回落
CONDA_MIRRORS="${CONDA_MIRRORS:-https://mirrors.tuna.tsinghua.edu.cn/anaconda/cloud/conda-forge https://mirror.nju.edu.cn/anaconda/cloud/conda-forge}"
CONDA_MIRROR="${CONDA_MIRROR:-${CONDA_MIRRORS%% *}}"
PYPI_MIRROR="${PYPI_MIRROR:-https://mirrors.ustc.edu.cn/pypi/simple}"
PYTHON_BIN="${PYTHON_BIN:-$HOME/.venvs/cda/bin/python}"
MAMBA_BIN="$MAMBA_ROOT/bin/micromamba"
CACHE_DIR="$HOME/.cache/cda-downloads"

log() { printf '\n[%s] %s\n' "$(date +%H:%M:%S)" "$*"; }

mkdir -p "$CACHE_DIR" "$MAMBA_ROOT/bin"

# libmamba 默认读超时太短（30s 无数据即失败），而镜像单文件下载速率只有 ~230KB/s、
# conda-forge 的 repodata.json.zst 单文件 29MB+，因此必须放宽超时与重试。
if [ ! -f "$HOME/.mambarc" ]; then
    log "写入 ~/.mambarc（镜像下载超时/重试参数）"
    cat > "$HOME/.mambarc" <<'RC'
remote_connect_timeout_secs: 60
remote_read_timeout_secs: 300
remote_max_retries: 10
remote_backoff_factor: 2
RC
fi

# 1. micromamba（conda 包形式，Python 解包，不需要系统 bzip2）
if [ ! -x "$MAMBA_BIN" ]; then
    log "下载 micromamba 包：$MICROMAMBA_PKG"
    ok=0
    for mirror in $CONDA_MIRRORS; do
        echo "  try $mirror"
        if curl -fLsS --retry 3 --retry-all-errors --max-time 600 \
            -o "$CACHE_DIR/$MICROMAMBA_PKG" \
            "$mirror/linux-64/$MICROMAMBA_PKG"; then
            ok=1; CONDA_MIRROR="$mirror"; break
        fi
    done
    if [ "$ok" -ne 1 ]; then
        echo "所有镜像均无法下载 micromamba 包：$CONDA_MIRRORS"
        exit 1
    fi
    ls -l "$CACHE_DIR/$MICROMAMBA_PKG"

    log "用 Python bz2 解包 bin/micromamba"
    "$PYTHON_BIN" - "$CACHE_DIR/$MICROMAMBA_PKG" "$MAMBA_ROOT" <<'PY'
import bz2, io, sys, tarfile, os, stat
pkg, root = sys.argv[1], sys.argv[2]
with tarfile.open(pkg, "r:bz2") as tf:
    member = next(m for m in tf.getmembers() if m.name.rstrip("/") == "bin/micromamba")
    data = tf.extractfile(member).read()
dest = os.path.join(root, "bin", "micromamba")
with open(dest, "wb") as fh:
    fh.write(data)
os.chmod(dest, os.stat(dest).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
print("extracted", dest, len(data), "bytes")
PY
fi
"$MAMBA_BIN" --version

# 2. 建环境：Verilator + Python + make + C/C++ 工具链
if [ ! -x "$ENV_PREFIX/bin/verilator" ]; then
    log "创建环境 $ENV_PREFIX（verilator=$VERILATOR_VERSION python=$PY_VERSION）"
    "$MAMBA_BIN" create -y -p "$ENV_PREFIX" --override-channels -c "$CONDA_MIRROR" \
        "verilator=$VERILATOR_VERSION" "python=$PY_VERSION" make gxx_linux-64 gcc_linux-64 \
        libzlib perl > "$CACHE_DIR/mamba_create.log" 2>&1 || {
            echo "--- micromamba create 失败，末尾 60 行 ---"
            tail -60 "$CACHE_DIR/mamba_create.log"
            exit 1
        }
    tail -5 "$CACHE_DIR/mamba_create.log"
else
    log "环境已存在，跳过创建：$ENV_PREFIX"
fi

# 2b. conda 的编译器名字带 triplet，而 verilator/cocotb 默认找裸 g++/gcc，
#     只在环境自己的 bin 内建软链接，不触碰系统路径。
if [ -x "$ENV_PREFIX/bin/x86_64-conda-linux-gnu-g++" ]; then
    [ -e "$ENV_PREFIX/bin/g++" ] || ln -s "$ENV_PREFIX/bin/x86_64-conda-linux-gnu-g++" "$ENV_PREFIX/bin/g++"
    [ -e "$ENV_PREFIX/bin/gcc" ] || ln -s "$ENV_PREFIX/bin/x86_64-conda-linux-gnu-gcc" "$ENV_PREFIX/bin/gcc"
fi
[ -x "$ENV_PREFIX/bin/g++" ] && "$ENV_PREFIX/bin/g++" --version | head -1

# 3. cocotb（走 USTC PyPI 镜像）
log "安装 cocotb==$COCOTB_VERSION"
"$ENV_PREFIX/bin/python" -m pip install --no-input --disable-pip-version-check \
    -i "$PYPI_MIRROR" "cocotb==$COCOTB_VERSION" > "$CACHE_DIR/pip_cocotb.log" 2>&1 || {
        echo "--- pip 安装 cocotb 失败，末尾 60 行 ---"
        tail -60 "$CACHE_DIR/pip_cocotb.log"
        exit 1
    }
tail -3 "$CACHE_DIR/pip_cocotb.log"

# 4. 验证：只打印真实输出，不做任何 PASS 判定
log "验证（真实命令输出）"
"$ENV_PREFIX/bin/verilator" --version
"$ENV_PREFIX/bin/python" --version
"$ENV_PREFIX/bin/python" -c 'import cocotb; print("cocotb", cocotb.__version__)'
"$ENV_PREFIX/bin/make" --version | head -1

log "完成"
