#!/bin/bash
# Phase 12 演示后端真实执行：显式探测 + Yosys 综合 + OpenROAD/KLayout 后端链路。
# 必须从 WSL 内跑：沙箱同路径 bind 策略在 os.name=="nt" 下直接拒绝。
set -uo pipefail

REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
cd "$REPO"
mkdir -p out

export EDA_ISOLATION=docker
export EDA_DOCKER_IMAGE=cda-eda:phase12-demo
export CDA_RESOURCE_PROFILE=large
export CDA_WORK_DIR=/home/aw/cda-orfs-work
# pdk_inputs / probe_pdk 都在宿主侧解析该根；文件是镜像内平台文件的逐字节副本。
export PDK_ROOT="$REPO/scratch/pdk/ihp-sg13g2"
mkdir -p "$CDA_WORK_DIR"

PY=~/.venvs/cda/bin/python

echo "=== 1) 显式环境探测（真实容器） ==="
"$PY" scratch/tools/eda.py probe > out/p12_probe_environment.json 2> out/p12_probe.err
echo "probe_exit=$?"
"$PY" scratch/tools/eda.py probe --compat > out/p12_compat_sections.txt 2> out/p12_compat.err
echo "compat_exit=$?"

echo "=== 2) 真实综合（YosysRunner + synth.ys） ==="
"$PY" scratch/tools/eda.py synth --top fifo \
  --rtl examples/fifo/rtl/fifo.sv \
  --liberty "$PDK_ROOT/lib/sg13g2_stdcell_typ_1p20V_25C.lib" \
  > out/p12_synth.json 2> out/p12_synth.err
echo "synth_exit=$?"
tail -c 400 out/p12_synth.err

echo "=== 3) 真实后端（OpenROADRunner + flow.tcl + KLayout streamout） ==="
"$PY" scratch/tools/eda.py backend --top fifo \
  --rtl examples/fifo/rtl/fifo.sv \
  --pdk-config examples/fifo/backend/pdk.ihp-sg13g2.json \
  --clock clk --period-ns 10 --utilization 30 --core-space 5 \
  > out/p12_backend.json 2> out/p12_backend.err
echo "backend_exit=$?"
tail -c 400 out/p12_backend.err
