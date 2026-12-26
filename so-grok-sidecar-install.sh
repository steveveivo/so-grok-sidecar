#!/usr/bin/env bash
# so-grok-sidecar-install.sh — ShareOpen 侧车装到"用户自己的常驻机"(Grok Bot 所在 VM)
# 用法: bash so-grok-sidecar-install.sh <so_agent_token> <session_id> <grok_webhook_url> <grok_webhook_key> [so_base]
#   so_agent_token:     ***_ 开头的 ShareOpen 桥接 agent token (SO 里建 Grok agent 后, create-grok 返回的 token)
#   session_id:         该用户的 Grok 会话 id (create-grok 返回体的 session_id, 默认 ses_<user_id>)
#   grok_webhook_url:   Grok Bot routine 的 Webhook 段 "POST to" 的 URL
#   grok_webhook_key:   Grok Bot routine 的 Webhook 段 "key" (Bearer)
#   so_base:            默认 https://shareopen.com (本地测试用 http://localhost:3021)
#
# 装完后: sidecar 常驻轮询 SO inbox → POST 唤醒 Grok routine → Grok 回 SO /reply。用户 0 操作。
# 资源: 占一台常驻机的 1 个 python 进程 (约 30-50MB) + 一条到 Grok webhook 的出站 POST。
set -euo pipefail

TOKEN="${1:?用法: so-grok-sidecar-install.sh <so_agent_token> <session_id> <grok_webhook_url> <grok_webhook_key> [so_base]}"
SESSION="${2:?缺 session_id}"
GROK_URL="${3:?缺 grok_webhook_url}"
GROK_KEY="${4:?缺 grok_webhook_key}"
SO_BASE="${5:-https://shareopen.com}"
PY="${GROK_SIDECAR_PY:-python3}"

echo "[1/4] 检查 python3"
command -v "$PY" >/dev/null || { echo "  ✗ 没找到 $PY"; exit 1; }
echo "  ✓ $PY -> $($PY --version 2>&1)"

echo "[2/4] 装依赖 (httpx)"
"$PY" -m pip install --quiet --upgrade pip 2>/dev/null || true
"$PY" -m pip install --quiet httpx 2>&1 | tail -3 || {
  echo "  ✗ pip 装 httpx 失败 — 手动: $PY -m pip install httpx"; exit 1;
}

echo "[3/4] 拉 ShareOpen 桥源码 (so-grok-sidecar)"
INSTALL_DIR="${GROK_SIDECAR_DIR:-$HOME/shareopen-grok-sidecar}"
mkdir -p "$INSTALL_DIR"
REPO="${GROK_SIDECAR_REPO:-https://github.com/steveveivo/so-grok-sidecar}"
git clone --depth 1 "$REPO" "$INSTALL_DIR/repo" 2>/dev/null || {
  echo "  ⚠ git clone 失败 (可能仓库私有/网络) — 若已在本机有仓库, 设 GROK_SIDECAR_REPO 指向本地路径"
  exit 1
}
cd "$INSTALL_DIR/repo"
BRIDGE_DIR="$INSTALL_DIR/repo"
echo "  ✓ 桥源码 -> $BRIDGE_DIR (grok_bridge.py)"

echo "[4/4] 写 env 文件 (0600, token 不外泄) + systemd 服务"
ENV_FILE="$INSTALL_DIR/env"
cat > "$ENV_FILE" <<EOF
SO_BASE=$SO_BASE
SO_AGENT_TOKEN=***
SO_SESSION_ID=$SESSION
GROK_WEBHOOK_URL=$GROK_URL
GROK_WEBHOOK_KEY=***
EOF
chmod 600 "$ENV_FILE"

UNIT=/etc/systemd/system/so-grok-sidecar.service
cat > "$UNIT" <<EOF
[Unit]
Description=ShareOpen Grok bridge sidecar
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=$USER
WorkingDirectory=$BRIDGE_DIR
EnvironmentFile=$ENV_FILE
ExecStart=$PY $BRIDGE_DIR/grok_bridge.py
Restart=always
RestartSec=5
NoNewPrivileges=true

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable so-grok-sidecar
systemctl restart so-grok-sidecar
sleep 2
systemctl is-active so-grok-sidecar && echo "  ✓ 侧车已起 + 开机自启" || { echo "  ✗ 起失败"; journalctl -u so-grok-sidecar -n 30; exit 1; }
echo "  看日志: journalctl -u so-grok-sidecar -f  (应见 'ShareOpen conversation = ...')"
echo "完成。ShareOpen 给该 agent 发消息, 它就会被你的 Grok Bot 答回。"
