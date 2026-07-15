"""Strategy parameter optimizer (analysis tool, no live trading).

Reads logs/trades.csv, fetches the real M1 price path for each closed trade
from MetaTrader 5, and re-simulates stop-loss / take-profit / break-even /
trailing-stop rules over a grid of parameters. It reports the combinations that
maximize a chosen metric (Profit Factor, Net Profit, or Recovery Factor).

This only *analyzes* historical trades - it never opens or closes positions.

Usage:
    python optimize.py                 # uses defaults, maximizes Profit Factor
    python optimize.py --metric net_profit
    python optimize.py --max-trades 200
"""

from __future__ import annotations

import argparse
import csv
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from logger import get_logger

logger = get_logger(__name__)

DEFAULT_CSV = "logs/trades.csv"


def _to_float(value) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _parse_dt(value: str) -> Optional[datetime]:
    if not value:
        return None
    try:
        return datetime.strptime(str(value), "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    except (ValueError, TypeError):
        return None


def load_trades(csv_path: str = DEFAULT_CSV) -> list[dict]:
    try:
        with open(csv_path, "r", encoding="utf-8", newline="") as fh:
            return list(csv.DictReader(fh))
    except FileNotFoundError:
        logger.error("optimize: %s not found", csv_path)
        return []


@dataclass
class PricePath:
    times: list[datetime]
    prices: list[float]


def fetch_path(symbol: str, start: datetime, end: datetime) -> Optional[PricePath]:
    """Fetch M1 candles between start and end for one trade's life."""

    try:
        import MetaTrader5 as mt5
    except ImportError:
        return None

    try:
        rates = mt5.copy_rates_range(symbol, mt5.TIMEFRAME_M1, start, end)
    except Exception as exc:  # noqa: BLE001
        logger.warning("optimize: copy_rates_range failed: %s", exc)
        return None

    if not rates:
        return None

    times = [datetime.fromtimestamp(int(r["time"]), tz=timezone.utc) for r in rates]
    prices = [float(r["close"]) for r in rates]
    return PricePath(times=times, prices=prices)


def simulate_trade(
    signal: str,
    entry: float,
    sl_points: float,
    tp_points: float,
    be_points: float,
    trail_points: float,
    point: float,
    tick_value: float,
    tick_size: float,
    volume: float,
    path: Optional[PricePath],
    fallback_exit: float,
) -> float:
    """Return the simulated profit (account currency) for one trade.

    If no price path is available, falls back to the recorded exit price so the
    optimizer still runs offline (SL/TP then never trigger - result equals the
    actual recorded outcome).
    """

    is_buy = signal.strip().upper() == "BUY"
    sl_price = entry - sl_points * point if is_buy else entry + sl_points * point
    tp_price = entry + tp_points * point if is_buy else entry - tp_points * point

    # Current stop-loss price (moves up for BUY, down for SELL).
    sl = sl_price
    be_triggered = False
    trailing_triggered = False

    def exit_with(price: float) -> float:
        diff = (price - entry) if is_buy else (entry - price)
        pts = diff / point if point else 0.0
        return pts / (tick_size / point if tick_size else point) * tick_value * volume

    if path is None or not path.prices:
        return exit_with(fallback_exit)

    for price in path.prices:
        profit_pts = ((price - entry) if is_buy else (entry - price)) / point

        # Break-even: move SL to entry once profit in points reaches threshold.
        if not be_triggered and profit_pts >= be_points:
            be_triggered = True
            sl = entry

        # Trailing: tighten SL by trail_points once in profit.
        if profit_pts > 0:
            if is_buy:
                new_sl = price - trail_points * point
                if new_sl > sl:
                    sl = new_sl
                    trailing_triggered = True
            else:
                new_sl = price + trail_points * point
                if new_sl < sl:
                    sl = new_sl
                    trailing_triggered = True

        # Check exit.
        if is_buy:
            if price <= sl:
                return exit_with(sl)
            if price >= tp_price:
                return exit_with(tp_price)
        else:
            if price >= sl:
                return exit_with(sl)
            if price <= tp_price:
                return exit_with(tp_price)

    # No exit inside the window: close at the last price.
    return exit_with(path.prices[-1])


@dataclass
class Metrics:
    net: float
    profit_factor: float
    win_rate: float
    recovery: float
    max_dd: float
    sharpe: float
    trades: int


def _sharpe(returns: list[float]) -> float:
    """Annualized Sharpe ratio from a series of per-trade returns."""

    if len(returns) < 2:
        return 0.0
    mean = sum(returns) / len(returns)
    var = sum((r - mean) ** 2 for r in returns) / (len(returns) - 1)
    std = var ** 0.5
    if std == 0:
        return 0.0
    # ~252 trading days per year for annualization.
    return (mean / std) * (252 ** 0.5)


def evaluate(
    trades: list[dict],
    sl: float,
    tp: float,
    be: float,
    trail: float,
    symbol: str,
    point: float,
    tick_value: float,
    tick_size: float,
) -> Metrics:
    profits: list[float] = []
    balance = 0.0
    peak = 0.0
    max_dd = 0.0

    for t in trades:
        entry = _to_float(t.get("entry_price"))
        exit_rec = _to_float(t.get("exit_price"))
        vol = _to_float(t.get("volume")) or 0.1
        dt = _parse_dt(t.get("datetime"))

        path = None
        if dt is not None:
            end = dt + __import__("datetime").timedelta(hours=12)
            path = fetch_path(symbol, dt, end)

        p = simulate_trade(
            signal=t.get("signal", ""),
            entry=entry,
            sl_points=sl,
            tp_points=tp,
            be_points=be,
            trail_points=trail,
            point=point,
            tick_value=tick_value,
            tick_size=tick_size,
            volume=vol,
            path=path,
            fallback_exit=exit_rec,
        )
        profits.append(p)
        balance += p
        if balance > peak:
            peak = balance
        if peak and balance < peak:
            max_dd = max(max_dd, peak - balance)

    gross_win = sum(p for p in profits if p > 0)
    gross_loss = abs(sum(p for p in profits if p < 0))
    net = gross_win - gross_loss
    wins = sum(1 for p in profits if p > 0)
    total = len(profits)
    win_rate = (wins / total * 100.0) if total else 0.0
    pf = (gross_win / gross_loss) if gross_loss > 0 else float("inf")
    recovery = (net / max_dd) if max_dd > 0 else float("inf")

    # Per-trade return fraction (for Sharpe), approximated from P/L.
    returns = [p / 10000.0 for p in profits] if profits else []
    sharpe = _sharpe(returns)
    return Metrics(net, pf, win_rate, recovery, max_dd, sharpe, total)


def _fmt(value) -> str:
    if value == float("inf"):
        return "inf"
    return f"{value:.2f}"


def main() -> None:
    parser = argparse.ArgumentParser(description="Strategy parameter optimizer")
    parser.add_argument("--csv", default=DEFAULT_CSV)
    parser.add_argument(
        "--metric",
        default="profit_factor",
        choices=["profit_factor", "net_profit", "recovery", "drawdown", "sharpe"],
        help="Objective to maximize (drawdown/sharpe are shown 'lower is better').",
    )
    parser.add_argument("--top", type=int, default=20, help="Number of combinations to show")
    parser.add_argument("--max-trades", type=int, default=0,
                        help="Limit number of trades analyzed (0 = all)")
    args = parser.parse_args()

    trades = load_trades(args.csv)
    if not trades:
        print("No trades to analyze.")
        return

    if args.max_trades > 0:
        trades = trades[: args.max_trades]

    symbol = trades[0].get("symbol") or "EURUSD"

    # Symbol trading specs (degrade gracefully if MT5 unavailable).
    point = 1e-05
    tick_value = 1.0
    tick_size = 1e-05
    try:
        import MetaTrader5 as mt5

        if mt5.initialize():
            info = mt5.symbol_info(symbol)
            if info is not None:
                point = float(getattr(info, "point", point) or point)
                tick_value = float(getattr(info, "trade_tick_value", tick_value) or tick_value)
                tick_size = float(getattr(info, "trade_tick_size", tick_size) or tick_size)
            mt5.shutdown()
    except Exception:  # noqa: BLE001
        logger.warning("optimize: MT5 specs unavailable; using defaults")

    # Parameter grids. TP > SL so break-even/trailing can engage.
    sl_grid = [80, 100, 120, 150, 200]
    tp_grid = [160, 200, 240, 300, 400]
    be_grid = [40, 60, 80, 100]
    trail_grid = [25, 40, 50, 80]

    def _metric_value(m: Metrics):
        # drawdown is minimized; everything else is maximized.
        if args.metric == "drawdown":
            return m.max_dd
        if args.metric == "sharpe":
            return m.sharpe
        return {
            "profit_factor": m.profit_factor,
            "net_profit": m.net,
            "recovery": m.recovery,
        }[args.metric]

    results = []
    for sl in sl_grid:
        for tp in tp_grid:
            if tp <= sl:
                continue
            for be in be_grid:
                if be >= tp:
                    continue
                for trail in trail_grid:
                    m = evaluate(trades, sl, tp, be, trail, symbol, point, tick_value, tick_size)
                    results.append((_metric_value(m), sl, tp, be, trail, m))

    # drawdown: lower is better.
    results.sort(key=lambda r: r[0] if r[0] != float("inf") else 1e18,
                 reverse=(args.metric != "drawdown"))

    label = "MAXIMIZE" if args.metric != "drawdown" else "MINIMIZE"
    print(f"\n=== Strategy Optimizer (metric={args.metric}, {label}) ===")
    print(f"Trades analyzed: {len(trades)}  Symbol: {symbol}")
    print(f"{'SL':>5} {'TP':>5} {'BE':>5} {'Trail':>6} | {'PF':>6} {'Net':>10} {'DD':>9} {'Rec':>7} {'Sharpe':>7} {'WR%':>6}")
    for _, sl, tp, be, trail, m in results[: max(1, args.top)]:
        print(
            f"{sl:>5} {tp:>5} {be:>5} {trail:>6} | "
            f"{_fmt(m.profit_factor):>6} {m.net:>10.2f} {m.max_dd:>9.2f} "
            f"{_fmt(m.recovery):>7} {_fmt(m.sharpe):>7} {m.win_rate:>6.1f}"
        )
    print("\nTop combination:")
    if results:
        _, sl, tp, be, trail, m = results[0]
        print(f"  STOPLOSS={sl}  TAKEPROFIT={tp}  BREAK_EVEN_POINTS={be}  TRAILING_STOP_POINTS={trail}")
        print(
            f"  -> Net={m.net:.2f}  PF={_fmt(m.profit_factor)}  "
            f"WinRate={m.win_rate:.1f}%  MaxDD={m.max_dd:.2f}  Recovery={_fmt(m.recovery)}"
        )
    print("\nNote: optimize over >=100-200 trades for statistically meaningful results.")


if __name__ == "__main__":
    main()
