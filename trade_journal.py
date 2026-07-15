"""Trade journal (CSV).

Records every *closed* trade into logs/trades.csv so the strategy can be
analyzed in Excel/CSV viewers. Open trades are tracked in memory; when a
tracked position disappears from the live list, its closing deal is looked up
and one row is appended. Existing history is never overwritten.
"""

from __future__ import annotations

import csv
import os
from datetime import datetime, timezone
from typing import Any, Optional

import MetaTrader5 as mt5

from logger import get_logger

COLUMNS = [
    "datetime",
    "ticket",
    "symbol",
    "signal",
    "volume",
    "entry_price",
    "exit_price",
    "sl",
    "tp",
    "profit",
    "balance",
    "result",
]


def _to_utc(dt: Any) -> str:
    """Format a datetime/epoch value as an ISO UTC string."""

    if isinstance(dt, datetime):
        value = dt
    else:
        try:
            value = datetime.fromtimestamp(float(dt), tz=timezone.utc)
        except (TypeError, ValueError, OverflowError):
            return ""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


class TradeJournal:
    """Append-only CSV journal of closed trades."""

    def __init__(self, log_dir: str = "logs", filename: str = "trades.csv") -> None:
        self._path = os.path.join(log_dir, filename)
        self._logger = get_logger(__name__)
        # In-memory map: ticket -> open-trade details.
        self._open: dict[int, dict] = {}
        # Queue of closed-trade details awaiting notification.
        self._closed_notify: list[dict] = []
        self._ensure_file()

    def _ensure_file(self) -> None:
        """Create the log directory and CSV header if missing."""

        try:
            directory = os.path.dirname(self._path)
            if directory and not os.path.isdir(directory):
                os.makedirs(directory, exist_ok=True)
            if not os.path.exists(self._path):
                with open(self._path, "w", newline="", encoding="utf-8") as fh:
                    writer = csv.DictWriter(fh, fieldnames=COLUMNS)
                    writer.writeheader()
        except Exception as exc:  # noqa: BLE001
            self._logger.exception("TradeJournal: failed to ensure CSV file: %s", exc)

    def record_open(self, position: Any, signal: Optional[str] = None) -> None:
        """Remember an open position so it can be matched when it closes."""

        try:
            ticket = int(getattr(position, "ticket", 0))
            if ticket == 0:
                return
            if signal is None:
                pos_type = int(getattr(position, "type", 0) or 0)
                signal = "BUY" if pos_type == 0 else "SELL"
            self._open[ticket] = {
                "ticket": ticket,
                "symbol": getattr(position, "symbol", ""),
                "signal": str(signal).strip().upper(),
                "volume": float(getattr(position, "volume", 0.0) or 0.0),
                "entry_price": float(getattr(position, "price_open", 0.0) or 0.0),
                "sl": float(getattr(position, "sl", 0.0) or 0.0),
                "tp": float(getattr(position, "tp", 0.0) or 0.0),
                "open_time": getattr(position, "time", None),
            }
        except Exception as exc:  # noqa: BLE001
            self._logger.exception("TradeJournal: failed to record open position: %s", exc)

    def _final_deal(self, ticket: int) -> Optional[Any]:
        """Return the closing deal for a position ticket, if available."""

        try:
            deals = mt5.history_deals_get(position=ticket)
        except Exception as exc:  # noqa: BLE001
            self._logger.exception("TradeJournal: history_deals_get failed: %s", exc)
            return None

        if not deals:
            return None

        # The closing deal is a DEAL_TYPE_SELL (1) or DEAL_TYPE_BUY (0).
        closing = [d for d in deals if int(getattr(d, "type", -1)) in (0, 1)]
        if not closing:
            return None
        # Closing deal is typically the last one for the position.
        return closing[-1]

    def pop_closed_notifications(self) -> list[dict]:
        """Return and clear the queue of recently-closed trade details."""

        queued = self._closed_notify
        self._closed_notify = []
        return queued

    def detect_closes(self) -> None:
        """Compare tracked open positions with the live list and log any that closed."""

        try:
            live = mt5.positions_get() or []
        except Exception as exc:  # noqa: BLE001
            self._logger.exception("TradeJournal: positions_get failed: %s", exc)
            return

        live_tickets = {int(getattr(p, "ticket", 0)) for p in live}
        closed_tickets = [t for t in self._open if t not in live_tickets]

        for ticket in closed_tickets:
            details = self._open.pop(ticket, None)
            if details is None:
                continue
            self._write_closed(details)

    def _write_closed(self, details: dict) -> None:
        """Look up the exit deal and append one CSV row."""

        ticket = details.get("ticket")
        deal = self._final_deal(ticket) if ticket else None

        if deal is not None:
            exit_price = float(getattr(deal, "price", details.get("entry_price", 0.0)) or 0.0)
            profit = float(getattr(deal, "profit", 0.0) or 0.0)
            close_time = getattr(deal, "time", None)
        else:
            exit_price = details.get("entry_price", 0.0)
            profit = 0.0
            close_time = None

        try:
            account = mt5.account_info()
            balance = float(account.balance) if account is not None else 0.0
        except Exception:  # noqa: BLE001
            balance = 0.0

        row = {
            "datetime": _to_utc(close_time if close_time is not None else datetime.now(timezone.utc)),
            "ticket": ticket,
            "symbol": details.get("symbol", ""),
            "signal": details.get("signal", ""),
            "volume": details.get("volume", 0.0),
            "entry_price": details.get("entry_price", 0.0),
            "exit_price": exit_price,
            "sl": details.get("sl", 0.0),
            "tp": details.get("tp", 0.0),
            "profit": round(profit, 2),
            "balance": round(balance, 2),
            "result": "WIN" if profit > 0 else ("LOSS" if profit < 0 else "BREAKEVEN"),
        }

        try:
            with open(self._path, "a", newline="", encoding="utf-8") as fh:
                writer = csv.DictWriter(fh, fieldnames=COLUMNS)
                writer.writerow(row)
            self._logger.info(
                "TradeJournal: wrote closed trade ticket=%s signal=%s profit=%s result=%s",
                ticket,
                row["signal"],
                row["profit"],
                row["result"],
            )
            # Queue the details for the Telegram notifier.
            self._closed_notify.append(row)
        except Exception as exc:  # noqa: BLE001
            self._logger.exception("TradeJournal: failed to write CSV row: %s", exc)
