"""Project settings.

Credentials are loaded from environment variables (optionally via a .env file)
so that secrets are never stored in source control. Trading parameters remain
as plain constants.
"""

from __future__ import annotations

import os
from pathlib import Path

# Load variables from a local .env file if present. The .env file is
# git-ignored; see .env.example for the expected keys.
try:
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
except ImportError:  # pragma: no cover
    # python-dotenv is optional; real environment variables still work.
    pass

# --- MetaTrader 5 credentials (from environment / .env) ---
MT5_LOGIN = os.getenv("MT5_LOGIN", "")
MT5_PASSWORD = os.getenv("MT5_PASSWORD", "")
MT5_SERVER = os.getenv("MT5_SERVER", "")

# --- Instrument / timeframe (multi-symbol portfolio) ---
# SYMBOLS is the full list of tradable instruments the portfolio manages.
# Change it here (or via the MT5_SYMBOLS env var) without touching any code.
# Demo-test configuration: only EURUSD + XAUUSD are traded. Change this list
# (or set the MT5_SYMBOLS env var) once enough statistics have been gathered.
SYMBOLS = [
    s.strip().upper()
    for s in os.getenv(
        "MT5_SYMBOLS",
        "EURUSD,XAUUSD",
    ).split(",")
    if s.strip()
]
# SYMBOL is kept for backward compatibility and defaults to the first entry of
# SYMBOLS (still overridable via MT5_SYMBOL).
SYMBOL = os.getenv("MT5_SYMBOL", SYMBOLS[0])
TIMEFRAME = os.getenv("MT5_TIMEFRAME", "M1")

# --- Portfolio limits ---
# Maximum simultaneous positions allowed per symbol. Symbols listed in
# PER_SYMBOL_MAX override this value.
MAX_POSITIONS_PER_SYMBOL = int(os.getenv("MAX_POSITIONS_PER_SYMBOL", "3"))
# Hard cap on the total number of open positions across the whole portfolio.
# Demo-test cap: keeps EURUSD (3) + XAUUSD (2) from opening too many at once.
MAX_TOTAL_POSITIONS = int(os.getenv("MAX_TOTAL_POSITIONS", "5"))

# Per-symbol override of MAX_POSITIONS_PER_SYMBOL for the demo instruments.
PER_SYMBOL_MAX = {
    "EURUSD": 3,
    "XAUUSD": 2,
}


def max_positions_for(symbol: str) -> int:
    """Return the maximum simultaneous positions allowed for `symbol`."""

    return int(PER_SYMBOL_MAX.get(str(symbol).strip().upper(), MAX_POSITIONS_PER_SYMBOL))

# --- Trading parameters ---
# Conservative starter profile: TP is larger than both break-even and trailing
# triggers, so break-even and trailing can actually engage before TP closes the
# trade. Risk:Reward = 1:2 (SL 120 / TP 240).
LOT = 0.1
STOPLOSS = 120
TAKEPROFIT = 240

# --- Risk management ---
# Percent of account balance to risk per trade (used for dynamic lot sizing).
RISK_PERCENT = 1.0

# Hard cap on position size regardless of the risk calculation. Protects
# against oversized orders caused by very tight stop-losses or misconfiguration.
MAX_LOT = 1.0

# Dedicated magic number so the bot only tracks/manages its own positions
# (manual trades with magic 0 are ignored by the portfolio limits).
MAGIC_NUMBER = 123456

MAX_SPREAD = 20

# Move Stop Loss to break-even when profit in points reaches this threshold
# (must be < TAKEPROFIT so it can engage before the trade closes).
BREAK_EVEN_POINTS = 60

# Trailing Stop distance in points.
TRAILING_STOP_POINTS = 40

# --- Notifications (Telegram) ---
# Optional. Leave empty to disable Telegram notifications.
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")

# --- Version (for startup/diagnostic notifications) ---
BOT_VERSION = "1.0-beta"
