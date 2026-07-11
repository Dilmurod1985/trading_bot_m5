"""Entry point for the MetaTrader 5 trading bot.

This project contains only architecture scaffolding and minimal runnable code.
No indicators, strategies, order placement, or risk management are implemented.
"""

from __future__ import annotations

from config import settings
from logger import get_logger
from mt5_connector import ensure_mt5_initialized


def main() -> None:
    """Main function.

    Imports required modules and validates configuration.
    No trading logic is executed.
    """

    _ = settings  # keep imported for configuration validation/readability
    logger = get_logger(__name__)
    logger.info("Bot scaffold started for symbol=%s timeframe=%s", settings.SYMBOL, settings.TIMEFRAME)

    # Optional: initialize MT5 session to ensure connectivity.
    # This does not place orders or implement any trading logic.
    ensure_mt5_initialized(logger=logger)


if __name__ == "__main__":
    main()

