"""Entry point for the MetaTrader 5 trading bot."""

from __future__ import annotations

import sys
from typing import Optional

from config import settings

import MetaTrader5 as mt5
import pandas as pd

# indicators.py exposes calculate_indicators. Keep the import optional so
# main.py can still start even if the implementation is missing.
try:
    from indicators import calculate_indicators  # type: ignore
except ImportError:  # pragma: no cover
    calculate_indicators = None

from logger import get_logger
from mt5_connector import ensure_mt5_initialized, shutdown_mt5, reconnect_mt5

from trade_journal import TradeJournal
from telegram_notifier import (
    notify_new_trade,
    notify_trade_closed,
    notify_error,
    notify_daily_report,
    notify_startup,
)
from heartbeat_watchdog import HealthMonitor

# order_manager depends on mt5_connector. Keep imports optional so main.py
# still starts and logs clearly if an implementation is missing.
try:
    from order_manager import (  # type: ignore
        close_position_by_signal,
        get_open_positions,
        move_to_break_even,
    )
except ImportError:  # pragma: no cover
    close_position_by_signal = None  # type: ignore[assignment]
    get_open_positions = None  # type: ignore[assignment]
    move_to_break_even = None  # type: ignore[assignment]

try:
    from order_manager import send_market_order  # type: ignore
except ImportError:  # pragma: no cover
    send_market_order = None  # type: ignore[assignment]

try:
    from order_manager import update_trailing_stop  # type: ignore
except ImportError:  # pragma: no cover
    update_trailing_stop = None  # type: ignore[assignment]

# strategies/ema_rsi.py exposes get_signal. Keep import optional.
try:
    from strategies.ema_rsi import get_signal  # type: ignore
except ImportError:  # pragma: no cover
    get_signal = None


def _timeframe_to_mt5(timeframe: str) -> int:
    """Convert project timeframe string to MT5 timeframe constant."""

    normalized = str(timeframe).strip().upper()
    mapping = {
        "M1": getattr(mt5, "TIMEFRAME_M1", None),
        "M2": getattr(mt5, "TIMEFRAME_M2", None),
        "M3": getattr(mt5, "TIMEFRAME_M3", None),
        "M4": getattr(mt5, "TIMEFRAME_M4", None),
        "M5": getattr(mt5, "TIMEFRAME_M5", None),
        "M6": getattr(mt5, "TIMEFRAME_M6", None),
        "M10": getattr(mt5, "TIMEFRAME_M10", None),
        "M12": getattr(mt5, "TIMEFRAME_M12", None),
        "M15": getattr(mt5, "TIMEFRAME_M15", None),
        "M20": getattr(mt5, "TIMEFRAME_M20", None),
        "M30": getattr(mt5, "TIMEFRAME_M30", None),
        "H1": getattr(mt5, "TIMEFRAME_H1", None),
        "H2": getattr(mt5, "TIMEFRAME_H2", None),
        "H3": getattr(mt5, "TIMEFRAME_H3", None),
        "H4": getattr(mt5, "TIMEFRAME_H4", None),
        "H6": getattr(mt5, "TIMEFRAME_H6", None),
        "H8": getattr(mt5, "TIMEFRAME_H8", None),
        "H12": getattr(mt5, "TIMEFRAME_H12", None),
        "D1": getattr(mt5, "TIMEFRAME_D1", None),
        "W1": getattr(mt5, "TIMEFRAME_W1", None),
        "MN1": getattr(mt5, "TIMEFRAME_MN1", None),
    }

    tf = mapping.get(normalized)
    if tf is None:
        raise ValueError(f"Unsupported TIMEFRAME={timeframe}")
    return int(tf)


def _fetch_last_100_candles() -> "pd.DataFrame":
    """Fetch the last 100 candles for SYMBOL/TIMEFRAME.

    Returns:
        pandas DataFrame with at least a time column (utc datetime).
    """

    timeframe = _timeframe_to_mt5(settings.TIMEFRAME)

    rates = mt5.copy_rates_from_pos(settings.SYMBOL, timeframe, 0, 100)
    if rates is None or len(rates) == 0:
        raise RuntimeError("copy_rates_from_pos returned empty result")

    df = pd.DataFrame(rates)
    # MT5 returns 'time' in seconds.
    if "time" in df.columns:
        df["time"] = pd.to_datetime(df["time"], unit="s", utc=True)
    return df


def _manage_open_positions(logger: object) -> None:
    """Apply break-even and trailing-stop management to all open positions.

    This runs on every loop cycle (independent of new-bar detection) so that
    stop-loss management is continuous while a position is open. A fresh
    positions list is fetched each time to avoid acting on stale data.
    """

    if get_open_positions is None:
        return

    try:
        positions = get_open_positions(symbol=settings.SYMBOL, logger=logger)
    except TypeError:
        positions = get_open_positions(symbol=settings.SYMBOL)
    except Exception as exc:  # noqa: BLE001
        logger.exception("Failed to get open positions: %s", exc)
        return

    if not positions:
        return

    for pos in positions:
        if move_to_break_even is not None:
            try:
                move_to_break_even(pos)
            except Exception as exc:  # noqa: BLE001
                logger.exception("Failed to move position to break-even: %s", exc)

        if update_trailing_stop is not None:
            try:
                update_trailing_stop(pos)
            except Exception as exc:  # noqa: BLE001
                logger.exception("Failed to update trailing stop: %s", exc)


def _notify_closed(details: dict, logger: object) -> None:
    """Send a Telegram alert when a tracked position has closed."""

    try:
        from statistics import compute_statistics, _read_rows  # type: ignore

        rows = _read_rows() or []
        from datetime import datetime, timezone

        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        day_rows = [
            r for r in rows
            if str(r.get("datetime", "")).startswith(today)
        ]
        stats = compute_statistics(day_rows) if day_rows else compute_statistics(rows)

        profit = float(details.get("profit", 0.0) or 0.0)
        notify_trade_closed(
            symbol=details.get("symbol", ""),
            signal=details.get("signal", ""),
            profit=profit,
            result=details.get("result", "WIN" if profit > 0 else ("LOSS" if profit < 0 else "BREAKEVEN")),
            balance=details.get("balance", 0.0),
            win_rate=stats.get("Win Rate", "N/A"),
            profit_factor=stats.get("Profit Factor", "N/A"),
        )
    except Exception as exc:  # noqa: BLE001
        logger.exception("Failed to send close notification: %s", exc)


def _log_startup_diagnostics(logger: object) -> None:
    """Log environment diagnostics required for production deployment."""

    try:
        ti = mt5.terminal_info()
        ai = mt5.account_info()
        version = getattr(ti, "version", None)
        build = getattr(ti, "build", None)
        path = getattr(ti, "path", None)
        broker = getattr(ai, "company", None) or getattr(ai, "broker", None)
        login = getattr(ai, "login", None)
        balance = float(getattr(ai, "balance", 0.0) or 0.0)
        leverage = getattr(ai, "leverage", None)
    except Exception as exc:  # noqa: BLE001
        logger.exception("Failed to collect startup diagnostics: %s", exc)
        return

    logger.info("================ Startup Diagnostics ================")
    logger.info("Bot version     : %s", settings.BOT_VERSION)
    logger.info("Python version  : %s", sys.version.split()[0])
    logger.info("MT5 version     : %s (build %s)", version, build)
    logger.info("Terminal path   : %s", path)
    logger.info("Account         : %s", login)
    logger.info("Broker          : %s", broker)
    logger.info("Balance         : %.2f", balance)
    logger.info("Leverage        : %s", leverage)
    logger.info("=====================================================")


def _install_crash_hook(logger: object) -> None:
    """Send a Telegram alert on any uncaught exception (supervisor restarts)."""

    import traceback

    original = sys.excepthook

    def _hook(exc_type, exc_value, exc_tb):
        try:
            tb_text = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
            logger.error("Uncaught exception:\n%s", tb_text)
            notify_error("Bot crashed", f"{exc_type.__name__}: {exc_value}")
        except Exception:  # noqa: BLE001
            pass
        if original:
            original(exc_type, exc_value, exc_tb)

    sys.excepthook = _hook


def main() -> None:
    """Main trading loop.

    Runs infinitely, every few seconds:
    - fetch last candles
    - calculate indicators
    - get strategy signal
    - manage open positions (open/close as needed)

    Stops only on KeyboardInterrupt.
    """

    import time

    logger = get_logger(
        __name__,
        log_file="logs/bot.log",
        error_file="logs/error.log",
    )

    cycle_sleep_seconds = 5

    logger.info(
        "Trading bot loop started for symbol=%s timeframe=%s",
        settings.SYMBOL,
        settings.TIMEFRAME,
    )

    _log_startup_diagnostics(logger)
    _install_crash_hook(logger)

    # Initialize MT5 once before entering the main loop.
    if not ensure_mt5_initialized(logger=logger):
        logger.error("MT5 initialization failed. Exiting.")
        return

    # Trade journal (writes a CSV row for every closed trade).
    journal = TradeJournal(log_dir="logs", filename="trades.csv")

    # Health monitor: heartbeat + disconnect/stale-data watchdog (background).
    monitor = HealthMonitor()
    monitor.start()

    # Send a startup notification with environment diagnostics (no-op if
    # Telegram is not configured).
    try:
        ai = mt5.account_info()
        acc_str = str(ai.login) if ai is not None else "n/a"
        bal = float(ai.balance) if ai is not None else 0.0
        ti = mt5.terminal_info()
        mt5_path = getattr(ti, "path", "n/a") if ti is not None else "n/a"
    except Exception:  # noqa: BLE001
        acc_str, bal, mt5_path = "n/a", 0.0, "n/a"
    notify_startup(
        symbol=settings.SYMBOL,
        timeframe=settings.TIMEFRAME,
        balance=bal,
        account=acc_str,
        mt5_path=mt5_path,
        python_version=sys.version.split()[0],
        bot_version=settings.BOT_VERSION,
    )

    # Anti-duplicate state (in-memory).
    last_signal: Optional[str] = None
    last_signal_bar_ts: Optional[int] = None

    # Daily-report bookkeeping.
    from datetime import datetime, timezone

    last_report_day: Optional[str] = None

    from utils.time_utils import is_new_bar, _extract_last_candle_time  # type: ignore

    try:
        while True:
            logger.info("Cycle start")

            try:
                # 0) Make sure the MT5 connection is still healthy.
                try:
                    reconnect_mt5(logger=logger, symbol=settings.SYMBOL)
                except Exception as exc:  # noqa: BLE001
                    logger.exception("Reconnect check failed: %s", exc)
                    notify_error("Reconnect failed", str(exc))

                # 1) Get latest candles.
                df = _fetch_last_100_candles()

                # 1.1) Update the watchdog: newest candle time + MT5 health.
                try:
                    last_dt = df["time"].iloc[-1] if "time" in df.columns else None
                    if last_dt is not None and hasattr(last_dt, "to_pydatetime"):
                        monitor.mark_candle(last_dt.to_pydatetime())
                    monitor.mark_connected(mt5.terminal_info() is not None)
                except Exception as exc:  # noqa: BLE001
                    logger.exception("Failed to update watchdog state: %s", exc)

                # 2) Detect and record any positions that closed since the last
                #    cycle (uses the live list already fetched for management).
                _manage_open_positions(logger)
                journal.detect_closes()

                # 2.1) Send Telegram alert for any trade that closed this cycle.
                closed = journal.pop_closed_notifications()
                for det in closed:
                    _notify_closed(det, logger)

                # 2.2) Daily report at local midnight.
                today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
                if last_report_day is None:
                    last_report_day = today
                elif today != last_report_day:
                    last_report_day = today
                    try:
                        from statistics import compute_statistics, _read_rows  # type: ignore

                        rows = _read_rows() or []
                        day_rows = [r for r in rows if str(r.get("datetime", "")).startswith(today)]
                        if day_rows:
                            stats = compute_statistics(day_rows)
                            notify_daily_report(
                                trades=int(stats.get("Total Trades", 0)),
                                wins=int(stats.get("Winning Trades", 0)),
                                losses=int(stats.get("Losing Trades", 0)),
                                win_rate=stats.get("Win Rate", "N/A"),
                                profit=float(stats.get("Net Profit", 0.0)),
                                balance=float(stats.get("Current Balance", 0.0)),
                            )
                    except Exception as exc:  # noqa: BLE001
                        logger.exception("Failed to send daily report: %s", exc)

                # 3) Signal-based entry/exit runs only once per new candle.
                if not is_new_bar(df):
                    logger.info("No new bar yet; skipping signal/entry logic")
                    time.sleep(cycle_sleep_seconds)
                    continue

                # Track bar timestamp to avoid re-sending the same signal.
                bar_ts = int(_extract_last_candle_time(df).timestamp())

                # 4) Calculate indicators.
                if calculate_indicators is None:
                    logger.error("calculate_indicators is None; cannot compute indicators")
                else:
                    df = calculate_indicators(df)

                # 5) Get strategy signal.
                signal = None
                if get_signal is not None:
                    try:
                        signal = get_signal(df)
                    except Exception as exc:  # noqa: BLE001
                        logger.exception("Failed to get signal: %s", exc)
                        signal = None

                normalized = None if signal is None else str(signal).strip().upper()
                logger.info("Strategy signal=%s", normalized)

                if normalized not in {"BUY", "SELL"}:
                    time.sleep(cycle_sleep_seconds)
                    continue

                # 5.1) Anti-duplicate signal on the same processed bar.
                if last_signal_bar_ts == bar_ts and last_signal == normalized:
                    logger.info(
                        "Anti-duplicate: same signal=%s already processed for bar_ts=%s; skipping order",
                        normalized,
                        bar_ts,
                    )
                    time.sleep(cycle_sleep_seconds)
                    continue

                # 6) Close opposite positions according to signal.
                if close_position_by_signal is not None:
                    try:
                        close_position_by_signal(normalized)
                        logger.info(
                            "Close-by-signal checked for signal=%s (bar_ts=%s)",
                            normalized,
                            bar_ts,
                        )
                    except Exception as exc:  # noqa: BLE001
                        logger.exception("Failed to close positions by signal: %s", exc)

                # 7) Open a new position if needed (duplicate prevention is enforced
                #    inside send_market_order).
                if send_market_order is not None:
                    try:
                        opened = bool(send_market_order(normalized))
                        if opened:
                            logger.info("Opened market position: %s", normalized)
                            last_signal = normalized
                            last_signal_bar_ts = bar_ts
                            # Track the opened position for the trade journal.
                            try:
                                current = get_open_positions(
                                    symbol=settings.SYMBOL, logger=logger
                                )
                                for pos in current:
                                    if pos.type == (0 if normalized == "BUY" else 1):
                                        journal.record_open(pos, signal=normalized)
                                        # Telegram alert for the new trade.
                                        try:
                                            acc = mt5.account_info()
                                            bal = float(acc.balance) if acc else 0.0
                                        except Exception:  # noqa: BLE001
                                            bal = 0.0
                                        notify_new_trade(
                                            symbol=settings.SYMBOL,
                                            signal=normalized,
                                            volume=float(getattr(pos, "volume", 0.0) or 0.0),
                                            entry=float(getattr(pos, "price_open", 0.0) or 0.0),
                                            sl=float(getattr(pos, "sl", 0.0) or 0.0),
                                            tp=float(getattr(pos, "tp", 0.0) or 0.0),
                                            balance=bal,
                                            risk_percent=settings.RISK_PERCENT,
                                        )
                                        break
                            except Exception as exc:  # noqa: BLE001
                                logger.exception("Failed to record open trade: %s", exc)
                        else:
                            logger.info(
                                "No position opened (result=%s) signal=%s",
                                opened,
                                normalized,
                            )
                    except Exception as exc:  # noqa: BLE001
                        logger.exception("Failed to open market order: %s", exc)
                else:
                    logger.error("send_market_order is not available")

            except Exception as exc:  # noqa: BLE001
                # Requirement: don't stop on error, just log and continue.
                logger.exception("Unhandled error in trading cycle: %s", exc)
                notify_error("Unhandled error in cycle", str(exc))

            # Wait before next cycle.
            time.sleep(cycle_sleep_seconds)

    except KeyboardInterrupt:
        logger.info("KeyboardInterrupt received. Shutting down...")
    finally:
        try:
            monitor.stop()
        except Exception:  # noqa: BLE001
            pass
        try:
            from statistics import print_statistics

            print_statistics()
        except Exception:  # noqa: BLE001
            pass
        try:
            shutdown_mt5(logger=logger)
        except Exception:  # pragma: no cover
            pass


if __name__ == "__main__":
    main()
