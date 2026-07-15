"""Portfolio manager.

Coordinates a multi-symbol trading portfolio. A single instance tracks every
configured symbol, evaluates the strategy per symbol, manages open positions
(break-even / trailing stop), enforces per-symbol and total position limits,
and keeps anti-duplicate signal state per symbol.

The bot only ever manages positions opened with its own MAGIC_NUMBER; manual
trades are ignored by the portfolio limits.
"""

from __future__ import annotations

import sys
from datetime import datetime, timezone
from typing import Dict, Optional

import MetaTrader5 as mt5

from config import settings
from logger import get_logger
from mt5_connector import (
    ensure_mt5_initialized,
    shutdown_mt5,
    reconnect_mt5,
    get_open_positions,
    fetch_last_candles,
    is_symbol_tradable,
)

from trade_journal import TradeJournal
from telegram_notifier import (
    notify_new_trade,
    notify_trade_closed,
    notify_error,
    notify_daily_report,
    notify_startup,
)
from heartbeat_watchdog import HealthMonitor
from utils.time_utils import _extract_last_candle_time  # type: ignore

# order_manager depends on mt5_connector. Keep imports optional so the manager
# still starts and logs clearly if an implementation is missing.
try:
    from order_manager import (  # type: ignore
        close_position_by_signal,
        move_to_break_even,
        send_market_order,
        update_trailing_stop,
    )
except ImportError:  # pragma: no cover
    close_position_by_signal = None  # type: ignore[assignment]
    move_to_break_even = None  # type: ignore[assignment]
    send_market_order = None  # type: ignore[assignment]
    update_trailing_stop = None  # type: ignore[assignment]

# indicators.py exposes calculate_indicators. Keep the import optional.
try:
    from indicators import calculate_indicators  # type: ignore
except ImportError:  # pragma: no cover
    calculate_indicators = None

# strategies/ema_rsi.py exposes get_signal. Keep import optional.
try:
    from strategies.ema_rsi import get_signal  # type: ignore
except ImportError:  # pragma: no cover
    get_signal = None


class PortfolioManager:
    """Multi-symbol trading portfolio controller."""

    def __init__(self, symbols: Optional[list] = None, logger: Optional[object] = None) -> None:
        self.symbols = [str(s).strip().upper() for s in (symbols or settings.SYMBOLS)]
        self.logger = logger or get_logger(__name__)
        self.journal = TradeJournal(log_dir="logs", filename="trades.csv")
        self.monitor = HealthMonitor()
        self.cycle_sleep_seconds = 5

        # Per-symbol in-memory state (anti-duplicate + new-bar detection).
        self._last_signal: Dict[str, Optional[str]] = {s: None for s in self.symbols}
        self._last_signal_bar_ts: Dict[str, Optional[int]] = {s: None for s in self.symbols}
        self._last_bar_ts: Dict[str, Optional[int]] = {s: None for s in self.symbols}

        # Daily-report bookkeeping.
        self._last_report_day: Optional[str] = None

    # --- public entry point -------------------------------------------------

    def run(self) -> None:
        """Run the trading loop until KeyboardInterrupt."""

        import time

        self.logger.info(
            "PortfolioManager started for symbols=%s timeframe=%s",
            self.symbols,
            settings.TIMEFRAME,
        )

        self._install_crash_hook()

        if not ensure_mt5_initialized(logger=self.logger):
            self.logger.error("MT5 initialization failed. Exiting.")
            return

        # Diagnostics must run AFTER init/login so account/terminal info is
        # populated (otherwise balance/version log as None).
        self._log_startup_diagnostics()

        self.monitor.start()
        self._notify_startup()

        try:
            while True:
                self.logger.info("Cycle start (symbols=%d)", len(self.symbols))

                try:
                    # 0) Keep the MT5 connection healthy.
                    self._health_check()

                    newest_candle = None
                    for symbol in self.symbols:
                        try:
                            df = fetch_last_candles(symbol)
                        except Exception as exc:  # noqa: BLE001
                            self.logger.exception("Failed to fetch candles for %s: %s", symbol, exc)
                            continue

                        last_dt = df["time"].iloc[-1] if "time" in df.columns else None
                        if last_dt is not None and hasattr(last_dt, "to_pydatetime"):
                            candle_dt = last_dt.to_pydatetime()
                            if newest_candle is None or candle_dt > newest_candle:
                                newest_candle = candle_dt

                        # Per-symbol analysis + open-position management.
                        self._manage_symbol(symbol, df)

                    # 1) Update the watchdog with the freshest candle seen.
                    if newest_candle is not None:
                        self.monitor.mark_candle(newest_candle)
                    self.monitor.mark_connected(mt5.terminal_info() is not None)

                    # 2) Detect/notify any positions that closed since last cycle.
                    self.journal.detect_closes()
                    for det in self.journal.pop_closed_notifications():
                        self._notify_closed(det)

                    # 3) Daily report at UTC midnight.
                    self._daily_report()

                except Exception as exc:  # noqa: BLE001
                    # Requirement: don't stop on error, just log and continue.
                    self.logger.exception("Unhandled error in trading cycle: %s", exc)
                    notify_error("Unhandled error in cycle", str(exc))

                time.sleep(self.cycle_sleep_seconds)

        except KeyboardInterrupt:
            self.logger.info("KeyboardInterrupt received. Shutting down...")
        finally:
            self._shutdown()

    # --- per-cycle helpers --------------------------------------------------

    def _health_check(self) -> None:
        try:
            reconnect_mt5(logger=self.logger, symbol=self.symbols[0] if self.symbols else None)
        except Exception as exc:  # noqa: BLE001
            self.logger.exception("Reconnect check failed: %s", exc)
            notify_error("Reconnect failed", str(exc))

    def _manage_symbol(self, symbol: str, df) -> None:
        """Manage existing positions and evaluate the strategy for one symbol."""

        # Skip symbols whose market is closed or trading-disabled (e.g. weekend,
        # XAUUSD out of session). Existing positions are left untouched because
        # their quotes are unavailable anyway while the market is closed.
        if not is_symbol_tradable(symbol, logger=self.logger):
            self.logger.info("%s: not tradable right now; skipping", symbol)
            return

        # Continuous management (break-even + trailing) for every open position
        # of this symbol. Runs every cycle, independent of new-bar detection.
        try:
            positions = get_open_positions(
                symbol=symbol, magic=settings.MAGIC_NUMBER, logger=self.logger
            )
        except Exception as exc:  # noqa: BLE001
            self.logger.exception("get_open_positions failed for %s: %s", symbol, exc)
            positions = []

        for pos in positions:
            self._manage_position(pos)

        # Signal-based entry/exit runs only once per new candle.
        if not self._is_new_bar(symbol, df):
            self.logger.info("%s: no new bar yet; skipping signal/entry logic", symbol)
            return

        bar_ts = int(_extract_last_candle_time(df).timestamp())

        # Calculate indicators.
        if calculate_indicators is not None:
            try:
                df = calculate_indicators(df)
            except Exception as exc:  # noqa: BLE001
                self.logger.exception("calculate_indicators failed for %s: %s", symbol, exc)
        else:
            self.logger.error("calculate_indicators is None; cannot compute indicators")

        # Get strategy signal.
        signal = None
        if get_signal is not None:
            try:
                signal = get_signal(df)
            except Exception as exc:  # noqa: BLE001
                self.logger.exception("get_signal failed for %s: %s", symbol, exc)
                signal = None

        normalized = None if signal is None else str(signal).strip().upper()
        self.logger.info("%s strategy signal=%s", symbol, normalized)

        if normalized not in {"BUY", "SELL"}:
            return

        # Anti-duplicate: skip if the same signal was already processed for this
        # exact bar (avoids re-sending the same order within one candle).
        if (
            self._last_signal_bar_ts.get(symbol) == bar_ts
            and self._last_signal.get(symbol) == normalized
        ):
            self.logger.info(
                "%s anti-duplicate: signal=%s already processed for bar_ts=%s; skipping",
                symbol,
                normalized,
                bar_ts,
            )
            return

        # Close opposite positions for this symbol according to the signal.
        if close_position_by_signal is not None:
            try:
                close_position_by_signal(normalized, symbol=symbol)
            except Exception as exc:  # noqa: BLE001
                self.logger.exception(
                    "close_position_by_signal failed for %s: %s", symbol, exc
                )

        # Open a new position if portfolio limits allow it.
        if send_market_order is not None:
            try:
                opened = bool(send_market_order(normalized, symbol=symbol))
            except Exception as exc:  # noqa: BLE001
                self.logger.exception("send_market_order failed for %s: %s", symbol, exc)
                opened = False

            if opened:
                self.logger.info("%s opened market position: %s", symbol, normalized)
                self._last_signal[symbol] = normalized
                self._last_signal_bar_ts[symbol] = bar_ts
                self._record_open(symbol, normalized)
            else:
                self.logger.info(
                    "%s: no position opened for signal=%s", symbol, normalized
                )
        else:
            self.logger.error("send_market_order is not available")

    def _is_new_bar(self, symbol: str, df) -> bool:
        """Return True only once per new candle for the given symbol."""

        last_dt = _extract_last_candle_time(df)
        last_ts = int(last_dt.timestamp())

        prev = self._last_bar_ts.get(symbol)
        if prev is None:
            self._last_bar_ts[symbol] = last_ts
            return True
        if last_ts == prev:
            return False
        self._last_bar_ts[symbol] = last_ts
        return True

    def _manage_position(self, position) -> None:
        """Apply break-even and trailing-stop management to a single position."""

        if move_to_break_even is not None:
            try:
                move_to_break_even(position)
            except Exception as exc:  # noqa: BLE001
                self.logger.exception(
                    "move_to_break_even failed ticket=%s: %s",
                    getattr(position, "ticket", None),
                    exc,
                )

        if update_trailing_stop is not None:
            try:
                update_trailing_stop(position)
            except Exception as exc:  # noqa: BLE001
                self.logger.exception(
                    "update_trailing_stop failed ticket=%s: %s",
                    getattr(position, "ticket", None),
                    exc,
                )

    def _record_open(self, symbol: str, signal: str) -> None:
        """Track a freshly opened position in the journal and notify Telegram."""

        try:
            positions = get_open_positions(
                symbol=symbol, magic=settings.MAGIC_NUMBER, logger=self.logger
            )
            target_type = 0 if signal == "BUY" else 1
            for pos in positions:
                if int(getattr(pos, "type", -1)) != target_type:
                    continue
                self.journal.record_open(pos, signal=signal)

                try:
                    acc = mt5.account_info()
                    bal = float(acc.balance) if acc else 0.0
                except Exception:  # noqa: BLE001
                    bal = 0.0

                notify_new_trade(
                    symbol=symbol,
                    signal=signal,
                    volume=float(getattr(pos, "volume", 0.0) or 0.0),
                    entry=float(getattr(pos, "price_open", 0.0) or 0.0),
                    sl=float(getattr(pos, "sl", 0.0) or 0.0),
                    tp=float(getattr(pos, "tp", 0.0) or 0.0),
                    balance=bal,
                    risk_percent=settings.RISK_PERCENT,
                )
                break
        except Exception as exc:  # noqa: BLE001
            self.logger.exception("Failed to record open trade for %s: %s", symbol, exc)

    # --- notifications / diagnostics ---------------------------------------

    def _notify_startup(self) -> None:
        try:
            ai = mt5.account_info()
            acc_str = str(ai.login) if ai is not None else "n/a"
            bal = float(ai.balance) if ai is not None else 0.0
            ti = mt5.terminal_info()
            mt5_path = getattr(ti, "path", "n/a") if ti is not None else "n/a"
        except Exception:  # noqa: BLE001
            acc_str, bal, mt5_path = "n/a", 0.0, "n/a"

        notify_startup(
            symbol=", ".join(self.symbols),
            timeframe=settings.TIMEFRAME,
            balance=bal,
            account=acc_str,
            mt5_path=mt5_path,
            python_version=sys.version.split()[0],
            bot_version=settings.BOT_VERSION,
        )

    def _notify_closed(self, details: dict) -> None:
        """Send a Telegram alert when a tracked position has closed."""

        try:
            from statistics import compute_statistics, _read_rows  # type: ignore

            rows = _read_rows() or []
            today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            day_rows = [r for r in rows if str(r.get("datetime", "")).startswith(today)]
            stats = (
                compute_statistics(day_rows)
                if day_rows
                else compute_statistics(rows)
            )

            profit = float(details.get("profit", 0.0) or 0.0)
            notify_trade_closed(
                symbol=details.get("symbol", ""),
                signal=details.get("signal", ""),
                profit=profit,
                result=details.get(
                    "result", "WIN" if profit > 0 else ("LOSS" if profit < 0 else "BREAKEVEN")
                ),
                balance=details.get("balance", 0.0),
                win_rate=stats.get("Win Rate", "N/A"),
                profit_factor=stats.get("Profit Factor", "N/A"),
            )
        except Exception as exc:  # noqa: BLE001
            self.logger.exception("Failed to send close notification: %s", exc)

    def _daily_report(self) -> None:
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if self._last_report_day is None:
            self._last_report_day = today
            return
        if today == self._last_report_day:
            return
        self._last_report_day = today

        try:
            from statistics import compute_statistics, _read_rows  # type: ignore

            rows = _read_rows() or []
            day_rows = [r for r in rows if str(r.get("datetime", "")).startswith(today)]
            if not day_rows:
                return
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
            self.logger.exception("Failed to send daily report: %s", exc)

    def _log_startup_diagnostics(self) -> None:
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
            self.logger.exception("Failed to collect startup diagnostics: %s", exc)
            return

        self.logger.info("================ Startup Diagnostics ================")
        self.logger.info("Bot version     : %s", settings.BOT_VERSION)
        self.logger.info("Python version  : %s", sys.version.split()[0])
        self.logger.info("MT5 version     : %s (build %s)", version, build)
        self.logger.info("Terminal path   : %s", path)
        self.logger.info("Account         : %s", login)
        self.logger.info("Broker          : %s", broker)
        self.logger.info("Balance         : %.2f", balance)
        self.logger.info("Leverage        : %s", leverage)
        self.logger.info("Symbols         : %s", ", ".join(self.symbols))
        self.logger.info("Max positions   : %s/symbol, %s total",
                         settings.MAX_POSITIONS_PER_SYMBOL, settings.MAX_TOTAL_POSITIONS)
        self.logger.info("=====================================================")

    def _install_crash_hook(self) -> None:
        """Send a Telegram alert on any uncaught exception (supervisor restarts)."""

        import traceback

        original = sys.excepthook

        def _hook(exc_type, exc_value, exc_tb):
            try:
                tb_text = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
                self.logger.error("Uncaught exception:\n%s", tb_text)
                notify_error("Bot crashed", f"{exc_type.__name__}: {exc_value}")
            except Exception:  # noqa: BLE001
                pass
            if original:
                original(exc_type, exc_value, exc_tb)

        sys.excepthook = _hook

    def _shutdown(self) -> None:
        try:
            self.monitor.stop()
        except Exception:  # noqa: BLE001
            pass
        try:
            from statistics import print_statistics

            print_statistics()
        except Exception:  # noqa: BLE001
            pass
        try:
            shutdown_mt5(logger=self.logger)
        except Exception:  # pragma: no cover
            pass
