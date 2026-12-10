#!/usr/bin/env bash
set -u
echo "PY: $(ls ~/.venvs/cda/bin/python 2>&1)"
~/.venvs/cda/bin/python -c "import langgraph,pymysql,minio,httpx,uvicorn; print('env-ok')" 2>&1 | tail -3
echo "DNS:"; getent hosts maas.qianwenaiapi.com 2>&1 | head -1
echo "CFG:"; ls ~/.config/chipdesign-agent/ 2>&1
echo "VERILATOR(eda env):"
EDAPY=~/.local/eda/bin/verilator
ls "$EDAPY" 2>&1 | head -1
echo "DOCKER:"; docker info --format '{{.ServerVersion}}' 2>&1 | head -1
