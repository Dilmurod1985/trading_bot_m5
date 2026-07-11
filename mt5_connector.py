"""MT5 connector (architecture scaffold).

This module is responsible for managing the MT5 connection lifecycle.
Trading logic is intentionally not implemented.
"""

from __future__ import annotations

from typing import Optional

import MetaTrader5 as mt5

from config import settings


def ensure_mt5_initialized(logger: Optional[object] = None) -> bool:
    """Initialize MT5 if not already initialized.

    Args:
        logger: Optional logger with .info/.warning/.error.

    Returns:
        True if MT5 is initialized successfully, otherwise False.
    """

    if mt5.terminal_info() is None:
        if logger:
            logger.info("Attempting to initialize MT5 terminal")

    if mt5.initialize(
        login=settings.MT5_LOGIN,
        password=settings.MT5_PASSWORD,
        server=settings.MT5_SERVER,
    ):
        if logger:
            logger.info("MT5 initialized")
        return True

    if logger:
        logger.error("MT5 initialization failed: %s", getattr(mt5, "last_error", lambda: None)())
    return False


def shutdown_mt5(logger: Optional[object] = None) -> None:
    """Shutdown MT5 connection."""

    mt5.shutdown()
    if logger:
        logger.info("MT5 shutdown")

