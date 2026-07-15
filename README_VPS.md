# VPS / 24×7 Deployment

This guide covers running the trading bot as a supervised, always-on service on
Windows or Linux. It assumes the trading logic is already verified on a demo
account locally.

> The bot does **not** self-restart. Restart-on-crash is delegated to the OS
> service manager (NSSM / Task Scheduler / systemd), which is more reliable.
> On any uncaught exception the bot logs a traceback to `logs/error.log` and
> sends a Telegram "Bot crashed" alert, then exits so the supervisor restarts it.

---

## Prerequisites (both platforms)

1. Python 3.10+ and a virtual environment with dependencies installed:
   ```bash
   python -m venv .venv
   .venv\Scripts\activate   # Windows
   # source .venv/bin/activate  # Linux
   pip install -r requirements.txt
   ```
2. Copy `.env.example` to `.env` and fill in:
   - `MT5_LOGIN`, `MT5_PASSWORD`, `MT5_SERVER`
   - `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` (optional but recommended)
3. MetaTrader 5 terminal installed and logged in with **AutoTrading enabled**
   (the green "AlgoTrading" button).
4. Keep the MT5 terminal running. On headless servers run it with
   `/autorun` and disable the "Disable algo trading when account changes"
   option.

---

## Windows VPS

### Option A — NSSM (recommended for servers)

Run as **Administrator**:
```bat
deployment\install_nssm.bat
```
This installs and starts the `TradingBotM5` service. It auto-restarts on exit.

Manage:
```bat
nssm stop TradingBotM5
nssm start TradingBotM5
nssm remove TradingBotM5
```

### Option B — Task Scheduler (auto-start on login/boot)

In an elevated PowerShell:
```powershell
$path = (Resolve-Path deployment\task_scheduler.xml).Path
Register-ScheduledTask -Xml (Get-Content $path | Out-String) -TaskName "TradingBotM5" -Force
```
The task runs `deployment\restart_bot.ps1`, a supervisor that relaunches the
bot up to 1000 times (10s delay between attempts).

Manual start/stop the bot loop:
```powershell
powershell -File deployment\restart_bot.ps1
```

---

## Linux VPS

1. Deploy the project to `/opt/trading_bot_m5` (or edit `deployment/install.sh`
   and `deployment/trading_bot.service` to match your path).
2. Install as a systemd service (run as root):
   ```bash
   sudo bash deployment/install.sh
   ```
3. The service uses `Restart=always`, so it auto-restarts 5s after any crash.
   Optional hardening: create a dedicated `tradingbot` user, set
   `User=/Group=` in the unit, and uncomment `EnvironmentFile=` to load `.env`.

Manage:
```bash
sudo systemctl status trading_bot_m5
sudo systemctl restart trading_bot_m5
sudo journalctl -u trading_bot_m5 -f
```

---

## Updating the bot

1. Pull/commit the new code.
2. Reinstall dependencies if `requirements.txt` changed:
   ```bash
   pip install -r requirements.txt
   ```
3. Restart the service:
   - Windows NSSM: `nssm restart TradingBotM5`
   - Windows Task Scheduler: restart the task
   - Linux: `sudo systemctl restart trading_bot_m5` (or `deployment/restart.sh`)

---

## Viewing logs

The bot writes rotating logs (max 10 MB each, keeps 10 backups):

- `logs/bot.log` — all levels
- `logs/error.log` — ERROR and above only

On Linux you can also use `journalctl -u trading_bot_m5`.

---

## Monitoring

- **Heartbeat** — every 6 hours the bot sends a 🟢 "Bot is alive" Telegram
  message with version, balance, open positions, and today's P/L.
- **Watchdog alerts** — Telegram warnings when:
  - MT5 connection is lost, or
  - no new candle arrives for more than 10 minutes.
- **Crash alert** — a Telegram "Bot crashed" message on any uncaught exception.

Tune intervals in `heartbeat_watchdog.py` (`heartbeat_hours`, `stale_minutes`).
