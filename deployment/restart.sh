#!/usr/bin/env bash
# Restart the trading bot service (Linux).
set -euo pipefail
SERVICE_NAME="trading_bot_m5"
systemctl restart "$SERVICE_NAME"
echo "Restarted ${SERVICE_NAME}."
systemctl status "$SERVICE_NAME" --no-pager || true
