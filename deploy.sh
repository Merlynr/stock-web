#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"
ROOT_DIR="$(pwd)"

BRANCH="${BRANCH:-master}"
SERVICE_NAME="${SERVICE_NAME:-stock-web}"
HOST="${HOST:-0.0.0.0}"
PORT="${PORT:-18888}"
LOG_FILE="${LOG_FILE:-stock-web.log}"
TAG_FILE="$ROOT_DIR/.deployed_tag"

DO_PULL=true
WATCH_TAG=false
TARGET_TAG=""
PREV_REF=""
STASHED=false

while (($# > 0)); do
  case "$1" in
    --no-pull) DO_PULL=false ;;
    --watch-tag) WATCH_TAG=true; DO_PULL=false ;;
    --tag)
      shift
      [[ $# -gt 0 ]] || { echo "缺少 --tag 参数值" >&2; exit 1; }
      TARGET_TAG="$1"
      DO_PULL=false
      ;;
    -h|--help)
      cat <<'EOF'
用法: ./deploy.sh [--no-pull] [--watch-tag] [--tag vX.Y.Z]
  --no-pull    跳过 git pull（使用当前本地代码重启）
  --watch-tag  定时检测远端最新 v*.*.* 标签，有新版本时自动升级并在失败时回滚
  --tag TAG    部署指定 Git 标签，失败时自动回滚到上一版本
EOF
      exit 0
      ;;
    *)
      echo "未知参数: $1" >&2
      exit 1
      ;;
  esac
  shift
done

restore_stash() {
  if [[ "$STASHED" == true ]]; then
    git stash pop -q || true
    STASHED=false
  fi
}

restart_service() {
  if command -v systemctl >/dev/null 2>&1 && systemctl list-unit-files "${SERVICE_NAME}.service" 2>/dev/null | grep -q "${SERVICE_NAME}.service"; then
    if [ "$(id -u)" -eq 0 ]; then
      systemctl restart "$SERVICE_NAME"
    else
      sudo systemctl restart "$SERVICE_NAME"
    fi
  else
    pkill -f "python3? .*backend\.py" || true
    sleep 1
    HOST="$HOST" PORT="$PORT" nohup python3 backend.py > "$LOG_FILE" 2>&1 9>&- &
  fi
}

check_health() {
  for _ in {1..10}; do
    if python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:${PORT}/status', timeout=3).read()" >/dev/null 2>&1; then
      return 0
    fi
    sleep 1
  done
  return 1
}

rollback_and_fail() {
  local reason="$1"
  if [[ -n "$PREV_REF" ]]; then
    echo "升级失败（${reason}），正在回滚到 ${PREV_REF}..." >&2
    if ! git diff --quiet || ! git diff --cached --quiet; then
      git stash push -q -m "deploy-autostash" && STASHED=true
    fi
    git checkout --detach "$PREV_REF" || true
    restore_stash
    restart_service || true
  fi
  echo "部署失败: ${reason}" >&2
  exit 1
}

if [[ "$WATCH_TAG" == true || -n "$TARGET_TAG" ]]; then
  if command -v flock >/dev/null 2>&1; then
    exec 9>"$ROOT_DIR/.deploy.lock"
    flock -n 9 || { echo "已有部署任务在运行，跳过本次检查。"; exit 0; }
  fi
  git fetch --tags --force origin
  if [[ "$WATCH_TAG" == true ]]; then
    TARGET_TAG="$(git tag -l 'v[0-9]*.[0-9]*.[0-9]*' --sort=-v:refname | head -n 1)"
    [[ -n "$TARGET_TAG" ]] || { echo "远端暂无 v*.*.* 发布标签，跳过。"; exit 0; }
    CURRENT_TAG=""
    [[ -f "$TAG_FILE" ]] && CURRENT_TAG="$(tr -d '[:space:]' < "$TAG_FILE")"
    [[ -n "$CURRENT_TAG" ]] || CURRENT_TAG="$(git describe --tags --exact-match HEAD 2>/dev/null || true)"
    if [[ "$TARGET_TAG" == "$CURRENT_TAG" ]]; then
      exit 0
    fi
    echo "发现新版本标签: ${TARGET_TAG}（当前: ${CURRENT_TAG:-none}），准备升级..."
  else
    git rev-parse -q --verify "refs/tags/$TARGET_TAG" >/dev/null || { echo "找不到标签: $TARGET_TAG" >&2; exit 1; }
  fi
  PREV_REF="$(git rev-parse HEAD)"
  if ! git diff --quiet || ! git diff --cached --quiet; then
    git stash push -q -m "deploy-autostash" && STASHED=true
  fi
  git checkout --detach "$TARGET_TAG" || { restore_stash; exit 1; }
  restore_stash
elif [[ "$DO_PULL" == true ]]; then
  echo "[1/4] 拉取最新代码 (origin/${BRANCH})..."
  git pull --ff-only origin "$BRANCH"
fi

echo "[2/4] 校验 Python 语法..."
python3 -m py_compile backend.py || rollback_and_fail "backend.py 语法校验失败"

echo "[3/4] 重启服务..."
restart_service || rollback_and_fail "服务重启失败"

echo "[4/4] 检查服务健康状态..."
if ! check_health; then
  rollback_and_fail "/status 健康检查超时"
fi

if [[ -n "$TARGET_TAG" ]]; then
  printf '%s\n' "$TARGET_TAG" > "$TAG_FILE"
fi
python3 -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:${PORT}/status', timeout=5).read().decode())"
echo "更新完成。"
