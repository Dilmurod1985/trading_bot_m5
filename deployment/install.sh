#!/usr/bin/env bash
# Install the trading bot as a systemd service (Linux).
# Run as root: sudo ./install.sh
set -euo pipefail

APP_DIR="/opt/trading_bot_m5"
SERVICE_NAME="trading_bot_m5"
SERVICE_FILE="/etc/systemd/system/${SERVICE_NAME}.service"

if [ ! -d "$APP_DIR" ]; then
    echo "ERROR: $APP_DIR not found. Deploy the project there first."
    exit 1
fi

# Copy the prepared unit, adjusting the working directory to the real path.
sed "s#/opt/trading_bot_m5#${APP_DIR}#g" "${APP_DIR}/deployment/trading_bot.service" > "$SERVICE_FILE"

systemctl daemon-reload
systemctl enable "$SERVICE_NAME"
systemctl restart "$SERVICE_NAME"

echo "Service ${SERVICE_NAME} installed and started."
systemctl status "$SERVICE_NAME" --no-pager || true
