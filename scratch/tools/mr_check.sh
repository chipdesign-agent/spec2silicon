#!/usr/bin/env bash
set -u
echo "USER=$USER HOME=$HOME"
echo -n "PY: "; ls /home/aw/.venvs/cda/bin/python 2>&1 | head -1
echo -n "DOCKER_SERVER: "; docker info --format '{{.ServerVersion}}' 2>&1 | head -1
echo "IMAGES:"
docker images --format '{{.Repository}}:{{.Tag}}' 2>&1 | grep -E 'cda-eda|mysql|minio' || echo '(none matched)'
echo "RUNNING_CONTAINERS:"
docker ps --format '{{.Names}} {{.Image}} {{.Status}}' 2>&1 | head -20
echo -n "REPO_FILE: "; ls /mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scratch/tools/serve_unified_isolated.py 2>&1 | head -1
echo -n "MAKE: "; ls /home/aw/.local/eda/bin/make 2>&1 | head -1
echo "ENV_DEPS:"
/home/aw/.venvs/cda/bin/python -c "import langgraph,pymysql,minio,httpx,uvicorn; print('env-ok')" 2>&1 | tail -2
