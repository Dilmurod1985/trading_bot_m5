"""Entry point for the MetaTrader 5 multi-symbol trading bot.

The trading logic lives in portfolio.PortfolioManager, which manages a
portfolio of symbols (per-symbol and total position limits, per-symbol
break-even / trailing-stop management, anti-duplicate signals, journaling,
Telegram alerts and the watchdog).
"""

from __future__ import annotations

from portfolio import PortfolioManager


def main() -> None:
    """Start the multi-symbol trading portfolio."""

    PortfolioManager().run()


if __name__ == "__main__":
    main()
