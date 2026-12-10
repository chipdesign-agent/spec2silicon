#!/usr/bin/env bash
# Phase 6.6 E 起草 / Phase 6.7 真实构建 / Phase 6.8 供应链修复：沙箱镜像的可复现构建入口（fail-closed，不猜 digest、不猜哈希）
#
# 用法：
#   scripts/docker_build.sh [tag]                      # 用下面的默认固定值
#   BASE_IMAGE='ubuntu:24.04@sha256:...' MAMBA_SHA256='...' scripts/docker_build.sh [tag]
#
# 为什么强制 digest / sha256：
#   * 裸 tag（ubuntu:24.04）随时可能被 registry 替换，构建结果不可复现；
#   * micromamba 包如果不校验哈希："下载到什么就装什么"。
#   任何一项缺失/格式不对都直接退出（2 = 用法错误；69 = 基础设施不可用），不降级。
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# 只流式打包冻结目标的白名单文件，不遍历仓库缓存或向 daemon 发送其他源码。
if [[ "${1:-}" == --frozen-fifo ]]; then
  local_ref='^[a-z0-9][a-z0-9._/-]*:[A-Za-z0-9_][A-Za-z0-9_.-]*$'
  if [[ "$#" -ne 4 || ! "$2" =~ $local_ref || ! "$4" =~ $local_ref \
        || ! "$3" =~ ^sha256:[0-9a-f]{64}$ || "$2" == "$4" ]]; then
    echo '用法：scripts/docker_build.sh --frozen-fifo <本地基础镜像> <完整镜像 ID> <新标签>' >&2
    exit 2
  fi
  if [[ "$(docker image inspect --format '{{.Id}}' "$2")" != "$3" ]]; then
    echo '基础镜像不存在或与批准的本地镜像 ID 不匹配' >&2
    exit 69
  fi
  if docker image inspect "$4" >/dev/null 2>&1; then
    echo '目标标签已存在，不覆盖历史镜像' >&2
    exit 2
  fi
  (
    cd "$REPO_ROOT"
    shopt -s nullglob
    files=(docker/Dockerfile docker/Dockerfile.dockerignore)
    while IFS= read -r rule || [[ -n "$rule" ]]; do
      rule="${rule%$'\r'}"
      [[ "$rule" == '!'* ]] || continue
      path="${rule:1}"
      case "$path" in
        'app/models/*.py') matches=(app/models/*.py) ;;
        *) matches=("$path") ;;
      esac
      [[ "${#matches[@]}" -gt 0 ]] || exit 2
      files+=("${matches[@]}")
    done < docker/Dockerfile.dockerignore
    for path in "${files[@]}"; do
      if [[ ! -f "$path" || "$(realpath -- "$path")" != "$REPO_ROOT/$path" ]]; then
        echo '冻结构建上下文包含缺失文件或越界路径' >&2
        exit 2
      fi
    done
    tar -cf - --transform='s,^docker/,,' -- "${files[@]}"
  ) | docker build --progress=plain --pull=false --network=none --target frozen-fifo \
      --build-arg BASE_IMAGE=scratch --build-arg EDA_TOOLS_IMAGE=scratch \
      --build-arg "FROZEN_BASE_IMAGE=$2" -t "$4" -
  [[ "$(docker image inspect --format '{{.Id}}' "$2")" == "$3" ]]
  docker image inspect --format 'IMAGE_ID={{.Id}}' "$4"
  exit 0
fi

# ---- 固定版本（2026-11-16 取值，需要更新时改这里，不要在命令行传裸 tag）----
# BASE_IMAGE：docker buildx imagetools inspect ubuntu:24.04
#   → linux/amd64 manifest digest（created 2026-11-10，revision cb8ca376b19a…）
DEFAULT_BASE_IMAGE="ubuntu:24.04@sha256:77eb101c607d6e3d4f5ad0c8a02c2136c689b98aba1f359e6502ba517e5c57ec"
# MAMBA_SHA256：官方发布页取
#   https://github.com/mamba-org/micromamba-releases/releases/download/2.9.0-0/micromamba-linux-64.sha256
#   本地下载后用 sha256sum 复核一致（18,292,808 B，ELF 静态二进制，非 tar.bz2）
DEFAULT_MAMBA_SHA256="366cd9cd8be14df1ab8ed50352a82111082a36686b2d389fdb79a92c3fafb3e3"
DEFAULT_MAMBA_VERSION="2.9.0-0"
# PIP_VERSION：cocotb 之前先把 pip 钉住。Phase 6.8 实测（PyPI JSON API + wheel 内容）：
#   26.2.2 → vendor msgpack 1.1.2 / urllib3 2.7.0（Scout 报的 6 High 来源）
#   26.3   → vendor msgpack 1.2.4 / urllib3 2.8.0（已修复）
DEFAULT_PIP_VERSION="26.3"

TAG="${1:-cda-eda:backend-demo}"
# 新工具包的真实版本与 digest 必须来自另行授权的探测/发布记录，不预置猜测值。
EDA_TOOLS_IMAGE="${EDA_TOOLS_IMAGE:-}"
EDA_TOOLS_MANIFEST_SHA256="${EDA_TOOLS_MANIFEST_SHA256:-}"
BASE_IMAGE="${BASE_IMAGE:-$DEFAULT_BASE_IMAGE}"
MAMBA_SHA256="${MAMBA_SHA256:-$DEFAULT_MAMBA_SHA256}"
MAMBA_VERSION="${MAMBA_VERSION:-$DEFAULT_MAMBA_VERSION}"
PIP_VERSION="${PIP_VERSION:-$DEFAULT_PIP_VERSION}"
# MAMBA_URL 可覆盖（受限网络下用代理源），但 sha256 不变，内容一致才会通过校验。
# Phase 6.8 实测 GitHub 直连 ~41 KB/s（18 MB 下载必超时）。
MAMBA_URL="${MAMBA_URL:-https://github.com/mamba-org/micromamba-releases/releases/download/${MAMBA_VERSION}/micromamba-linux-64}"
# CONDA_CHANNEL 可覆盖为镜像站 URL（受限网络下官方源单包反复 partial file）；包完整性仍由 repodata sha256 校验。
CONDA_CHANNEL="${CONDA_CHANNEL:-conda-forge}"

infra_fault() {
  echo "INFRA_FAULT: $*" >&2
  exit 69
}

# 工具包必须锁定带版本的镜像和版本清单哈希；缺配置时在接触 daemon 前停止。
if [[ ! "$EDA_TOOLS_IMAGE" =~ ^[a-z0-9][a-z0-9._/-]*:[A-Za-z0-9._-]+@sha256:[0-9a-f]{64}$ ]] \
   || [[ "$EDA_TOOLS_IMAGE" == *:latest@* ]]; then
  echo "用法错误：EDA_TOOLS_IMAGE 必须为非 latest 的 name:version@sha256:<64 hex>" >&2
  exit 2
fi
if [[ ! "$EDA_TOOLS_MANIFEST_SHA256" =~ ^[0-9a-f]{64}$ ]]; then
  echo "用法错误：必须提供工具包 versions.json 的真实 EDA_TOOLS_MANIFEST_SHA256" >&2
  exit 2
fi

# 1) daemon 必须健康：不可用就报 INFRA_FAULT，不去猜
if ! docker info >/dev/null 2>&1; then
  infra_fault "docker daemon 不可达（docker info 退出码非 0），无法构建镜像"
fi

# 2) 基础镜像必须带 digest
if [[ -z "$BASE_IMAGE" ]]; then
  cat >&2 <<'EOF'
用法错误：BASE_IMAGE 为空。
请先取得官方基础镜像 digest（需要 registry 可达）：
  docker buildx imagetools inspect ubuntu:24.04
然后：
  BASE_IMAGE='ubuntu:24.04@sha256:...' MAMBA_SHA256='...' scripts/docker_build.sh cda-eda:6.8

可选覆盖（默认值见文件头部）：PIP_VERSION=26.3（pip 自带 vendored msgpack/urllib3 随版本变）、
CONDA_CHANNEL=conda-forge、MAMBA_URL=<micromamba 下载地址>。校验（@sha256 / MAMBA_SHA256）不接受空值。
EOF
  exit 2
fi
if [[ ! "$BASE_IMAGE" =~ @sha256:[0-9a-f]{64}$ ]]; then
  echo "用法错误：BASE_IMAGE 必须形如 name:tag@sha256:<64 hex>，收到：$BASE_IMAGE" >&2
  exit 2
fi

# 3) micromamba 包必须给出 sha256（仓库里不预置未验证的哈希）
if [[ ! "$MAMBA_SHA256" =~ ^[0-9a-f]{64}$ ]]; then
  echo "用法错误：MAMBA_SHA256 必须是 64 位十六进制（micromamba 压缩包的 sha256）" >&2
  exit 2
fi

if docker image inspect "$TAG" >/dev/null 2>&1; then
  echo "目标镜像标签已存在，请使用新标签；不覆盖历史镜像：$TAG" >&2
  exit 2
fi

echo "==> 构建 $TAG"
echo "    EDA_TOOLS_IMAGE=$EDA_TOOLS_IMAGE"
echo "    EDA_TOOLS_MANIFEST_SHA256=$EDA_TOOLS_MANIFEST_SHA256"
echo "    BASE_IMAGE=$BASE_IMAGE"
echo "    MAMBA_VERSION=$MAMBA_VERSION"
echo "    MAMBA_SHA256=$MAMBA_SHA256"
echo "    MAMBA_URL=$MAMBA_URL"
echo "    CONDA_CHANNEL=$CONDA_CHANNEL"
echo "    PIP_VERSION=$PIP_VERSION"
echo "    DOCKERFILE=$REPO_ROOT/docker/Dockerfile"

docker build \
  --platform linux/amd64 \
  --progress=plain \
  --build-arg "BASE_IMAGE=$BASE_IMAGE" \
  --build-arg "EDA_TOOLS_IMAGE=$EDA_TOOLS_IMAGE" \
  --build-arg "EDA_TOOLS_MANIFEST_SHA256=$EDA_TOOLS_MANIFEST_SHA256" \
  --build-arg "MAMBA_VERSION=$MAMBA_VERSION" \
  --build-arg "MAMBA_SHA256=$MAMBA_SHA256" \
  --build-arg "MAMBA_URL=$MAMBA_URL" \
  --build-arg "CONDA_CHANNEL=$CONDA_CHANNEL" \
  --build-arg "PIP_VERSION=$PIP_VERSION" \
  -f "$REPO_ROOT/docker/Dockerfile" \
  -t "$TAG" \
  "$REPO_ROOT/docker"
# 构建上下文故意只给 docker/：Dockerfile 没有任何 COPY，把仓库根当上下文只会把
# 工件目录与 .env 白送给 build daemon（本机 9p 上还会明显变慢）。

echo "==> 构建完成：$TAG"
docker image inspect "$TAG" \
  --format 'IMAGE_ID={{.Id}} SIZE={{.Size}} ARCH={{.Architecture}} OS={{.Os}}'
docker image inspect "$TAG" --format '{{json .RepoDigests}}' || true
echo "==> 镜像内工具链自检"
docker run --rm --network=none "$TAG" sh -lc \
  'verilator --version; make --version | head -n1; python -V; python -c "import cocotb;print(\"cocotb\", cocotb.__version__)"; id -u; command -v neo4j || echo NEO4J_ABSENT'
echo "==> 供应链自检（pip 必须是钉住的那个版本，vendored msgpack/urllib3 必须已是修复版）"
docker run --rm --network=none "$TAG" sh -lc \
  'python -m pip --version; grep -E "^(msgpack|urllib3|setuptools)==" /opt/eda/env/lib/python3.12/site-packages/pip/_vendor/vendor.txt; python -c "import msgpack" 2>&1 | tail -n1; python -c "import urllib3" 2>&1 | tail -n1'
