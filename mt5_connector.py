"""MT5 connector (architecture scaffold).

This module is responsible for managing the MT5 connection lifecycle.
Trading logic is intentionally not implemented.
"""

from __future__ import annotations

from typing import Optional

import MetaTrader5 as mt5

from config import settings


def ensure_mt5_initialized(logger: Optional[object] = None) -> bool:
    """Initialize MT5 and login.

    Args:
        logger: Optional logger with .info/.warning/.error.

    Returns:
        True if MT5 is initialized successfully, otherwise False.
    """

    if mt5.terminal_info() is None:
        if logger:
            logger.info("Attempting to initialize MT5 terminal")

    if not mt5.initialize():
        if logger:
            logger.error(
                "MT5 initialization failed: %s",
                getattr(mt5, "last_error", lambda: None)(),
            )
        print("MT5 initialization failed:", getattr(mt5, "last_error", lambda: None)())
        return False

    login_raw = settings.MT5_LOGIN
    try:
        login = int(login_raw)
    except (TypeError, ValueError):
        if logger:
            logger.error("MT5_LOGIN must be convertible to int. Got: %r", login_raw)
        print("MT5_LOGIN must be convertible to int. Got:", login_raw)
        return False

    # Do not change password/server values: only pass them into mt5.login().
    if mt5.login(
        login=login,
        password=str(settings.MT5_PASSWORD),
        server=str(settings.MT5_SERVER),
    ):
        if logger:
            logger.info("MT5 logged in")
        return True

    if logger:
        logger.error(
            "MT5 login failed: %s",
            getattr(mt5, "last_error", lambda: None)(),
        )
    print("MT5 login failed:", getattr(mt5, "last_error", lambda: None)())
    return False


def _mt5_is_healthy(symbol: Optional[str] = None) -> bool:
    """Quick healthcheck for MT5 connection.

    Args:
        symbol: Optional symbol to check via symbol_info_tick.

    Returns:
        True if connection looks healthy.
    """

    if mt5.terminal_info() is None:
        return False

    if symbol:
        tick = mt5.symbol_info_tick(symbol)
        if tick is None:
            return False

    return True


def reconnect_mt5(
    logger: Optional[object] = None,
    max_retries: int = 5,
    retry_sleep_seconds: int = 2,
    symbol: Optional[str] = None,
) -> bool:
    """Reconnect to MT5 (shutdown -> initialize -> login).

    This is used by the bot when any critical MT5 call fails.
    """

    for attempt in range(1, max_retries + 1):
        try:
            if _mt5_is_healthy(symbol=symbol):
                if logger:
                    logger.info("MT5 already healthy; reconnect not required")
                return True
        except Exception:
            # healthcheck failure -> will try to reconnect
            pass

        if logger:
            logger.warning("Reconnecting MT5 (attempt %s/%s)...", attempt, max_retries)

        try:
            mt5.shutdown()
        except Exception:
            pass

        ok = ensure_mt5_initialized(logger=logger)
        if not ok:
            if logger:
                logger.warning("Reconnect attempt %s failed", attempt)
            if attempt < max_retries:
                import time

                time.sleep(retry_sleep_seconds)
            continue

        if symbol and not _mt5_is_healthy(symbol=symbol):
            if logger:
                logger.warning("Reconnect succeeded but healthcheck failed for symbol=%s", symbol)
            if attempt < max_retries:
                import time

                time.sleep(retry_sleep_seconds)
            continue

        if logger:
            logger.info("MT5 reconnect successful")
        return True

    if logger:
        logger.error("MT5 reconnect failed after %s retries", max_retries)
    return False


def get_open_positions(
    symbol: Optional[str] = None,
    logger: Optional[object] = None,
    magic: Optional[int] = None,
) -> list:
    """Return the list of currently open MT5 positions.

    Args:
        symbol: Optional symbol filter (e.g. "EURUSD").
        logger: Optional logger with .info/.warning/.error.
        magic: Optional magic number filter. When provided, only positions
            opened with this magic number are returned.

    Returns:
        A list of MT5 position objects (empty list if none or on error).
    """

    try:
        positions = mt5.positions_get(symbol=symbol) if symbol else mt5.positions_get()
    except Exception as exc:  # noqa: BLE001
        if logger:
            logger.exception("get_open_positions: positions_get raised: %s", exc)
        return []

    if positions is None:
        if logger:
            logger.warning(
                "get_open_positions: positions_get returned None (symbol=%s) last_error=%s",
                symbol,
                getattr(mt5, "last_error", lambda: None)(),
            )
        return []

    result = list(positions)

    if magic is not None:
        result = [p for p in result if getattr(p, "magic", None) == magic]

    if logger:
        logger.info("get_open_positions: found %s position(s) for symbol=%s", len(result), symbol)

    return result


def shutdown_mt5(logger: Optional[object] = None) -> None:
    """Shutdown MT5 connection."""

    mt5.shutdown()
    if logger:
        logger.info("MT5 shutdown")


