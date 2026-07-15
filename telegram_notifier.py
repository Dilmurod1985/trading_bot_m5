"""Telegram notifications.

Sends trade/lifecycle alerts to a Telegram chat. Credentials come from
config.settings (TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID). If either is empty,
all methods become no-ops so the bot runs fine without Telegram configured.
"""

from __future__ import annotations

import html
from typing import Optional

from logger import get_logger

try:
    import requests
except ImportError:  # pragma: no cover
    requests = None

from config import settings

logger = get_logger(__name__)

_API_URL = "https://api.telegram.org/bot{token}/sendMessage"


def _enabled() -> bool:
    return bool(settings.TELEGRAM_BOT_TOKEN) and bool(settings.TELEGRAM_CHAT_ID)


def send_message(text: str, parse_mode: Optional[str] = "HTML") -> bool:
    """Send a plain/markdown message to the configured chat.

    Returns True on success, False if disabled or on error.
    """

    if not _enabled():
        return False

    if requests is None:
        logger.warning("telegram_notifier: 'requests' not installed; cannot send")
        return False

    url = _API_URL.format(token=settings.TELEGRAM_BOT_TOKEN)
    payload = {
        "chat_id": settings.TELEGRAM_CHAT_ID,
        "text": text,
        # disable_preview avoids link previews cluttering the message
        "disable_web_page_preview": True,
    }
    if parse_mode:
        payload["parse_mode"] = parse_mode

    try:
        resp = requests.post(url, json=payload, timeout=10)
        if resp.status_code != 200:
            logger.error("telegram_notifier: send failed (%s): %s", resp.status_code, resp.text)
            return False
        return True
    except Exception as exc:  # noqa: BLE001
        logger.exception("telegram_notifier: send error: %s", exc)
        return False


def _money(value: float) -> str:
    try:
        return f"{value:,.2f}"
    except (TypeError, ValueError):
        return str(value)


def notify_new_trade(symbol: str, signal: str, volume: float, entry: float,
                     sl: float, tp: float, balance: float, risk_percent: float) -> None:
    """Notify about a newly opened trade."""

    msg = (
        "📈 <b>NEW TRADE</b>\n\n"
        f"<b>{html.escape(signal)} {html.escape(symbol)}</b>\n\n"
        f"Volume: {_money(volume)}\n"
        f"Entry: {entry}\n"
        f"SL: {sl}\n"
        f"TP: {tp}\n\n"
        f"Balance: {_money(balance)} USD\n"
        f"Risk: {risk_percent}%\n"
    )
    send_message(msg)


def notify_trade_closed(symbol: str, signal: str, profit: float, result: str,
                        balance: float, win_rate: str, profit_factor) -> None:
    """Notify about a closed trade with its P/L and current stats."""

    sign = "+" if profit >= 0 else ""
    msg = (
        "✅ <b>TRADE CLOSED</b>\n\n"
        f"<b>{html.escape(signal)} {html.escape(symbol)}</b>\n\n"
        f"Profit:\n{sign}{_money(profit)} USD\n"
        f"Result:\n{html.escape(result)}\n\n"
        f"Balance:\n{_money(balance)} USD\n"
        f"WinRate:\n{win_rate}\n"
        f"Profit Factor:\n{profit_factor}\n"
    )
    send_message(msg)


def notify_startup(symbol: str, timeframe: str, balance: float, account: str,
                   mt5_path: str, python_version: str, bot_version: str) -> None:
    """Notify that the bot has started, with environment diagnostics."""

    msg = (
        "🤖 <b>Trading Bot Started</b>\n\n"
        f"Version: {html.escape(bot_version)}\n"
        f"Symbol: {html.escape(symbol)}\n"
        f"Timeframe: {html.escape(timeframe)}\n"
        f"Balance: {_money(balance)} USD\n"
        f"Account: {html.escape(account)}\n"
        f"MT5 Path: {html.escape(mt5_path)}\n"
        f"Python: {html.escape(python_version)}\n"
    )
    send_message(msg)


def notify_error(title: str, detail: str = "") -> None:
    """Notify about an error/warning (e.g. MT5 error, reconnect)."""

    msg = f"⚠ <b>{html.escape(title)}</b>"
    if detail:
        msg += f"\n\n{html.escape(detail)}"
    send_message(msg)


def notify_daily_report(trades: int, wins: int, losses: int, win_rate: str,
                        profit: float, balance: float) -> None:
    """Notify the daily summary report."""

    sign = "+" if profit >= 0 else ""
    msg = (
        "📊 <b>Daily Report</b>\n\n"
        f"Trades: {trades}\n"
        f"Wins: {wins}\n"
        f"Losses: {losses}\n"
        f"WinRate: {win_rate}\n\n"
        f"Profit:\n{sign}{_money(profit)} USD\n\n"
        f"Balance:\n{_money(balance)} USD\n"
    )
    send_message(msg)
