"""Heartbeat and watchdog.

Runs alongside the trading loop in a background thread and:

- sends a Telegram heartbeat every HEARTBEAT_HOURS with version, balance,
  open positions and today's P/L;
- watches for MT5 disconnect and for stale data (no new candle for more than
  STALE_MINUTES) and alerts via Telegram.

All failures are swallowed so the monitor never crashes the bot.
"""

from __future__ import annotations

import threading
import time
from datetime import datetime, timezone
from typing import Callable, Optional

import MetaTrader5 as mt5

from config import settings
from logger import get_logger
from telegram_notifier import notify_error


class HealthMonitor:
    """Background monitor for heartbeat and watchdog alerts."""

    def __init__(
        self,
        on_heartbeat: Optional[Callable[[], None]] = None,
        heartbeat_hours: float = 6.0,
        stale_minutes: float = 10.0,
    ) -> None:
        self._logger = get_logger(__name__)
        self._on_heartbeat = on_heartbeat
        self._heartbeat_hours = heartbeat_hours
        self._stale_minutes = stale_minutes
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

        # Shared state, updated by the main loop.
        self.last_candle_time: Optional[datetime] = None
        self.mt5_connected: bool = True
        self._warned_stale = False
        self._warned_disconnect = False

    # --- state setters called from the main loop ---

    def mark_candle(self, candle_time: datetime) -> None:
        self.last_candle_time = candle_time
        if self._warned_stale:
            self._warned_stale = False

    def mark_connected(self, connected: bool) -> None:
        self.mt5_connected = connected
        if connected and self._warned_disconnect:
            self._warned_disconnect = False

    # --- lifecycle ---

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="health-monitor", daemon=True)
        self._thread.start()
        self._logger.info("HealthMonitor started")

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)
        self._logger.info("HealthMonitor stopped")

    # --- internal loop ---

    def _run(self) -> None:
        heartbeat_interval = self._heartbeat_hours * 3600.0
        last_heartbeat = time.monotonic()
        stale_delta = self._stale_minutes * 60.0

        while not self._stop.is_set():
            try:
                now = time.monotonic()
                if now - last_heartbeat >= heartbeat_interval:
                    last_heartbeat = now
                    self._send_heartbeat()

                self._check_disconnect()
                self._check_stale(stale_delta)
            except Exception as exc:  # noqa: BLE001
                self._logger.exception("HealthMonitor error: %s", exc)

            # Sleep in small slices so stop() is responsive.
            self._stop.wait(30.0)

    def _check_disconnect(self) -> None:
        try:
            connected = self.mt5_connected and (mt5.terminal_info() is not None)
        except Exception:  # noqa: BLE001
            connected = False

        if not connected and not self._warned_disconnect:
            self._warned_disconnect = True
            notify_error("MT5 disconnected", "Watchdog: terminal connection lost.")
            self._logger.warning("Watchdog: MT5 disconnected")

    def _check_stale(self, stale_delta: float) -> None:
        if self.last_candle_time is None:
            return
        age = (datetime.now(timezone.utc) - self.last_candle_time).total_seconds()
        if age > stale_delta and not self._warned_stale:
            self._warned_stale = True
            notify_error(
                "No new candle",
                f"Watchdog: no new candle for {int(age)}s (> {int(stale_delta)}s).",
            )
            self._logger.warning("Watchdog: stale data detected (%.0fs)", age)

    def _send_heartbeat(self) -> None:
        try:
            balance = 0.0
            open_count = 0
            today_profit = 0.0
            account = mt5.account_info()
            if account is not None:
                balance = float(account.balance)
                open_count = len(mt5.positions_get() or [])

            today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            try:
                from statistics import _read_rows, compute_statistics  # type: ignore

                rows = _read_rows() or []
                day_rows = [r for r in rows if str(r.get("datetime", "")).startswith(today)]
                if day_rows:
                    today_profit = float(compute_statistics(day_rows).get("Net Profit", 0.0))
            except Exception:  # noqa: BLE001
                today_profit = 0.0

            msg = (
                "🟢 <b>Bot is alive</b>\n\n"
                f"Version: {settings.BOT_VERSION}\n"
                f"Balance: {balance:,.2f} USD\n"
                f"Open positions: {open_count}\n"
                f"Today P/L: {today_profit:,.2f} USD\n"
            )
            from telegram_notifier import send_message

            send_message(msg)
            self._logger.info("Heartbeat sent (balance=%.2f open=%s)", balance, open_count)
        except Exception as exc:  # noqa: BLE001
            self._logger.exception("Heartbeat failed: %s", exc)

        # Also allow the caller-provided hook (e.g. custom heartbeat extras).
        if self._on_heartbeat:
            try:
                self._on_heartbeat()
            except Exception as exc:  # noqa: BLE001
                self._logger.exception("Heartbeat hook failed: %s", exc)
