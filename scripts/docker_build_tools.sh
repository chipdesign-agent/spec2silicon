#!/usr/bin/env bash
# 工具包镜像的生产入口（fail-closed）：把固定上游 Linux 发行包装成 /opt/eda-tools。
#
# 用法：
#   EDA_TOOLS_LOCK=docker/tools/toolchain.lock.json \
#     scripts/docker_build_tools.sh cda-eda-tools:<真实版本>
#
# 约定：
#   * 锁文件是唯一构建输入；示例 docker/tools/toolchain.lock.example.json 故意带
#     全零占位摘要，会被 bundle check 拒绝，不能直接拿来构建；
#   * 脚本只生成构建上下文（scratch/toolchain-build/<tag>），不改仓库配置、
#     不自动回填 digest、不覆盖同 tag 的已有镜像；
#   * 构建在 docker 内联网下载上游包，但每个包都必须通过锁定的 sha256；
#     版本输出与锁定期望逐字节不符时构建失败；
#   * 不删除、不清理：上下文与日志保留在原地供复核。
#
# 退出码：2 = 用法/锁文件错误；69 = 基础设施不可用（daemon 或磁盘）。
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

TAG="${1:-}"
EDA_TOOLS_LOCK="${EDA_TOOLS_LOCK:-docker/tools/toolchain.lock.json}"
PYTHON="${PYTHON:-python3}"
#: 构建工具包需要数 GiB 临时空间；低于此值直接报基础设施问题，不启动构建。
MIN_FREE_GIB="${MIN_FREE_GIB:-2}"

infra_fault() {
  echo "INFRA_FAULT: $*" >&2
  exit 69
}

usage_error() {
  echo "用法错误：$*" >&2
  exit 2
}

[[ -n "$TAG" ]] || usage_error "必须显式给出输出 tag，例如 cda-eda-tools:1.2.3"
[[ "$TAG" =~ ^[a-z0-9][a-z0-9._/-]*:[A-Za-z0-9._-]+$ ]] \
  || usage_error "tag 必须形如 name:版本（小写仓库名），收到：$TAG"
[[ "$TAG" != *:latest ]] || usage_error "不允许 latest 标签"
[[ -f "$EDA_TOOLS_LOCK" ]] || usage_error \
  "工具包锁不存在：$EDA_TOOLS_LOCK（从 docker/tools/toolchain.lock.example.json 复制并替换真实值）"

SLUG="$(printf '%s' "$TAG" | tr '/:' '__')"
CONTEXT="$REPO_ROOT/scratch/toolchain-build/$SLUG"

command -v docker >/dev/null 2>&1 || infra_fault "找不到 docker CLI"
docker info >/dev/null 2>&1 || infra_fault "docker daemon 不可达（docker info 退出码非 0）"
if docker image inspect "$TAG" >/dev/null 2>&1; then
  usage_error "目标 tag 已存在，请换新版本号；不覆盖历史镜像：$TAG"
fi

free_kib="$(df -Pk "$REPO_ROOT" | awk 'NR==2 {print $4}')"
[[ "$free_kib" =~ ^[0-9]+$ ]] || infra_fault "无法读取磁盘余量"
if (( free_kib < MIN_FREE_GIB * 1024 * 1024 )); then
  infra_fault "可用空间不足 ${MIN_FREE_GIB} GiB（当前约 $((free_kib / 1024)) MiB）"
fi

echo "==> 生成构建上下文（不下载、不构建）"
args_out="$("$PYTHON" -m app.tools.eda.bundle prepare \
  --lock "$EDA_TOOLS_LOCK" --out "$CONTEXT")" \
  || usage_error "工具包锁未通过校验（详见上面的 bundle 报错）"
BASE_IMAGE="$(printf '%s\n' "$args_out" | sed -n 's/^BASE_IMAGE=//p')"
MANIFEST_SHA256="$(printf '%s\n' "$args_out" | sed -n 's/^MANIFEST_SHA256=//p')"
[[ "$BASE_IMAGE" =~ ^[a-z0-9][a-z0-9._/-]*:[A-Za-z0-9._-]+@sha256:[0-9a-f]{64}$ ]] \
  || usage_error "锁文件的基础镜像不是 固定版本@sha256"
[[ "$MANIFEST_SHA256" =~ ^[0-9a-f]{64}$ ]] \
  || usage_error "锁文件未产出合法的清单哈希"

echo "    EDA_TOOLS_LOCK=$EDA_TOOLS_LOCK"
echo "    BASE_IMAGE=$BASE_IMAGE"
echo "    MANIFEST_SHA256=$MANIFEST_SHA256"
echo "    CONTEXT=$CONTEXT"

echo "==> 构建工具包镜像 $TAG"
docker build \
  --platform linux/amd64 \
  --progress=plain \
  --build-arg "BASE_IMAGE=$BASE_IMAGE" \
  -f "$REPO_ROOT/docker/tools/Dockerfile" \
  -t "$TAG" \
  "$CONTEXT"

echo "==> 复核容器内真实版本清单"
docker run --rm --network=none "$TAG" cat /opt/eda-tools/versions.json \
  > "$CONTEXT/versions.json"
actual_manifest="$("$PYTHON" -m app.tools.eda.bundle verify \
  --lock "$EDA_TOOLS_LOCK" --versions "$CONTEXT/versions.json" \
  | sed -n 's/^MANIFEST_SHA256=//p')"
[[ "$actual_manifest" =~ ^[0-9a-f]{64}$ ]] \
  || usage_error "版本清单复核对未产出哈希"

docker image inspect "$TAG" --format 'IMAGE_ID={{.Id}} SIZE={{.Size}} ARCH={{.Architecture}} OS={{.Os}}'
repo_digests="$(docker image inspect "$TAG" --format '{{json .RepoDigests}}' || true)"
echo "RepoDigests=$repo_digests"

cat <<EOF

==> 工具包镜像已产出：$TAG
    版本清单哈希（写入 EDA_TOOLS_MANIFEST_SHA256）：$actual_manifest
    构建上下文保留在：$CONTEXT

    下一步构建仿真镜像时，两个值都必须来自真实记录：
      EDA_TOOLS_IMAGE=<仓库名>:<固定版本>@sha256:<远端 manifest 摘要>
      EDA_TOOLS_MANIFEST_SHA256=$actual_manifest

    注意：IMAGE_ID 是本地 config digest，不能冒充 RepoDigests 里的 manifest 摘要；
    仓库没有 RepoDigests 时，需先按发布流程得到真实远端摘要，不能手填。
EOF
