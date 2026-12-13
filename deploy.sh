#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

BRANCH="${BRANCH:-master}"
SERVICE_NAME="${SERVICE_NAME:-stock-web}"
HOST="${HOST:-127.0.0.1}"
PORT="${PORT:-18888}"
LOG_FILE="${LOG_FILE:-stock-web.log}"

echo "[1/4] 拉取最新代码 (origin/${BRANCH})..."
git pull --ff-only origin "$BRANCH"

echo "[2/4] 校验 Python 语法..."
python3 -m py_compile backend.py

echo "[3/4] 重启服务..."
if command -v systemctl >/dev/null 2>&1 && systemctl list-unit-files "${SERVICE_NAME}.service" 2>/dev/null | grep -q "${SERVICE_NAME}.service"; then
  if [ "$(id -u)" -eq 0 ]; then
    systemctl restart "$SERVICE_NAME"
  else
    sudo systemctl restart "$SERVICE_NAME"
  fi
else
  pkill -f "python3? .*backend\.py" || true
  sleep 1
  HOST="$HOST" PORT="$PORT" nohup python3 backend.py > "$LOG_FILE" 2>&1 &
fi

echo "[4/4] 检查服务健康状态..."
sleep 2
python3 -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:${PORT}/status', timeout=5).read().decode())"
echo "更新完成。"
