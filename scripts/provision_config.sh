#!/usr/bin/env bash
# 生产环境配置部署：把 LLM 凭据文件放到仓库之外（不该进镜像、不该入库），
# 供启动脚本或 systemd 通过 CHIPDESIGN_ENV_FILE 指向。
#
# 设计原则：
#   * 不打印任何值，只打印目标路径、权限与写入的键名；
#   * 目标已存在时拒绝覆盖（--force 才覆盖），避免把线上配置冲掉；
#   * 关键键缺失直接失败（不生成半残配置，不让下游静默退回默认端点）。
#
# 用法：
#   scripts/provision_config.sh --help
#   sudo scripts/provision_config.sh --target /etc/chipdesign-agent --from "$HOME/.config/chipdesign-agent/env.qwen"
#   LLM_MODE=live LLM_BASE_URL=... LLM_API_KEY=... LLM_MODEL=... LLM_RECORD_DIR=/var/lib/cda/records \
#     scripts/provision_config.sh --target /etc/chipdesign-agent --from-env
set -uo pipefail

TARGET_DIR="${HOME}/.config/chipdesign-agent"
NAME=".env"
SOURCE_FILE=""
FROM_ENV=0
FORCE=0
DRY_RUN=0
ALLOW_DEFAULT_ENDPOINT=0

REQUIRED_KEYS="LLM_MODE LLM_API_KEY LLM_MODEL LLM_BASE_URL"
ALL_KEYS="LLM_MODE LLM_BASE_URL LLM_API_KEY LLM_MODEL LLM_MAX_TOKENS LLM_RECORD_DIR"

usage() {
  cat <<'EOF'
生产环境配置部署（把凭据放到仓库外）

参数：
  --target DIR          目标目录，默认 $HOME/.config/chipdesign-agent
                        系统级部署用 /etc/chipdesign-agent（需 sudo）
  --name FILE           目标文件名，默认 .env（多来源可用 env.qwen）
  --from FILE           从现成文件复制（只复制，不改内容）
  --from-env            从当前环境变量生成（只写入 LLM_* 键）
  --force               目标已存在时覆盖（默认拒绝）
  --dry-run             只显示将做什么，不落盘
  --allow-default-endpoint
                        允许 LLM_BASE_URL 为空（会退回 https://api.openai.com/v1，不推荐）
  -h, --help            显示本帮助

退出码：0 成功；1 参数错误；2 目标已存在；3 关键配置缺失；4 源文件不可读
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    --target) TARGET_DIR="${2:-}"; shift 2 || exit 1 ;;
    --name) NAME="${2:-}"; shift 2 || exit 1 ;;
    --from) SOURCE_FILE="${2:-}"; shift 2 || exit 1 ;;
    --from-env) FROM_ENV=1; shift ;;
    --force) FORCE=1; shift ;;
    --dry-run) DRY_RUN=1; shift ;;
    --allow-default-endpoint) ALLOW_DEFAULT_ENDPOINT=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "未知参数：$1" >&2; usage >&2; exit 1 ;;
  esac
done

if [ -z "$TARGET_DIR" ] || [ -z "$NAME" ]; then
  echo "参数错误：--target 与 --name 不能为空" >&2
  exit 1
fi
if [ "$FROM_ENV" -eq 0 ] && [ -z "$SOURCE_FILE" ]; then
  echo "参数错误：必须指定 --from FILE 或 --from-env" >&2
  exit 1
fi
if [ "$FROM_ENV" -eq 1 ] && [ -n "$SOURCE_FILE" ]; then
  echo "参数错误：--from 与 --from-env 只能二选一" >&2
  exit 1
fi

TARGET_PATH="${TARGET_DIR%/}/${NAME}"

# 只读来源、取键值（不打印值）
read_keys_from_file() {
  sed -n 's/^[[:space:]]*\(export[[:space:]]\+\)\?\([A-Za-z_][A-Za-z0-9_]*\)[[:space:]]*=.*/\2/p' "$1"
}

value_of_env() {
  # 只返回是否非空，绝不回显
  [ -n "${1:-}" ] && echo "yes" || echo "no"
}

key_present_in_file() {
  # $1=file $2=key -> yes/no（非空）
  if sed -n "s/^[[:space:]]*\(export[[:space:]]\+\)\?$2[[:space:]]*=[[:space:]]*\(.*\)$/\2/p" "$1" \
      | grep -q '[^[:space:]"'"'"']'; then
    echo "yes"
  else
    echo "no"
  fi
}

if [ "$FROM_ENV" -eq 0 ]; then
  [ -r "$SOURCE_FILE" ] || { echo "源文件不可读：$SOURCE_FILE" >&2; exit 4; }
  for key in $REQUIRED_KEYS; do
    if [ "$(key_present_in_file "$SOURCE_FILE" "$key")" = "no" ]; then
      if [ "$key" = "LLM_BASE_URL" ] && [ "$ALLOW_DEFAULT_ENDPOINT" -eq 1 ]; then
        echo "WARN_EMPTY_KEY=$key（已显式允许退回默认端点）"
        continue
      fi
      echo "关键配置缺失：$key（源文件 $SOURCE_FILE）" >&2
      exit 3
    fi
  done
  KEYS=$(read_keys_from_file "$SOURCE_FILE" | sort -u | tr '\n' ' ')
else
  for key in $REQUIRED_KEYS; do
    if [ "$(value_of_env "${!key:-}")" = "no" ]; then
      if [ "$key" = "LLM_BASE_URL" ] && [ "$ALLOW_DEFAULT_ENDPOINT" -eq 1 ]; then
        echo "WARN_EMPTY_KEY=$key（已显式允许退回默认端点）"
        continue
      fi
      echo "关键环境变量缺失：$key" >&2
      exit 3
    fi
  done
  KEYS=$(for key in $ALL_KEYS; do [ -n "${!key:-}" ] && printf '%s ' "$key"; done)
fi

echo "TARGET=$TARGET_PATH"
echo "KEYS=$KEYS"

if [ -e "$TARGET_PATH" ] && [ "$FORCE" -eq 0 ]; then
  echo "目标已存在，拒绝覆盖：$TARGET_PATH（如需覆盖加 --force）" >&2
  exit 2
fi

if [ "$DRY_RUN" -eq 1 ]; then
  echo "DRY_RUN=1（未落盘）"
  exit 0
fi

umask 077
mkdir -p "$TARGET_DIR" || { echo "无法创建目录：$TARGET_DIR" >&2; exit 1; }
chmod 700 "$TARGET_DIR" 2>/dev/null || true

TMP="${TARGET_PATH}.tmp.$$"
trap 'rm -f "$TMP"' EXIT

if [ "$FROM_ENV" -eq 0 ]; then
  cp -- "$SOURCE_FILE" "$TMP" || { echo "复制失败" >&2; exit 1; }
else
  : > "$TMP"
  for key in $ALL_KEYS; do
    value="${!key:-}"
    if [ -n "$value" ]; then
      printf '%s=%s\n' "$key" "$value" >> "$TMP"
    fi
  done
fi

chmod 600 "$TMP" 2>/dev/null || true
mv -f -- "$TMP" "$TARGET_PATH" || { echo "落盘失败" >&2; exit 1; }
trap - EXIT

PERM=$(stat -c '%a' "$TARGET_PATH" 2>/dev/null || echo "unknown")
echo "DEPLOYED=$TARGET_PATH"
echo "PERM=$PERM"
echo "NEXT: 在服务环境里设置 CHIPDESIGN_ENV_FILE=$TARGET_PATH"
echo "VERIFY: python scripts/smoke_llm.py --json   # 只做配置探测，不发起网络请求"
