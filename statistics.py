"""Trading statistics.

Reads logs/trades.csv and prints a performance summary. Pure analytics -
no trading logic is touched.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from logger import get_logger

DEFAULT_CSV = "logs/trades.csv"


def _read_rows(csv_path: str = DEFAULT_CSV) -> Optional[list[dict]]:
    """Read the trades CSV into a list of dict rows. Returns None if missing."""

    try:
        import pandas as pd  # type: ignore
    except ImportError:
        pd = None

    if pd is not None:
        try:
            df = pd.read_csv(csv_path, encoding="utf-8")
        except FileNotFoundError:
            return None
        except Exception as exc:  # noqa: BLE001
            get_logger(__name__).exception("statistics: pandas read failed: %s", exc)
            return None
        if df.empty:
            return []
        return df.to_dict(orient="records")

    # Fallback to the csv module.
    import csv

    try:
        with open(csv_path, "r", encoding="utf-8", newline="") as fh:
            rows = list(csv.DictReader(fh))
    except FileNotFoundError:
        return None
    except Exception as exc:  # noqa: BLE001
        get_logger(__name__).exception("statistics: csv read failed: %s", exc)
        return None
    return rows


def _to_float(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def compute_statistics(rows: list[dict]) -> dict:
    """Compute trading metrics from a list of trade-row dicts."""

    total = len(rows)
    wins = [r for r in rows if str(r.get("result", "")).strip().upper() == "WIN"]
    losses = [r for r in rows if str(r.get("result", "")).strip().upper() == "LOSS"]
    breakeven = [r for r in rows if str(r.get("result", "")).strip().upper() == "BREAKEVEN"]
    buys = [r for r in rows if str(r.get("signal", "")).strip().upper() == "BUY"]
    sells = [r for r in rows if str(r.get("signal", "")).strip().upper() == "SELL"]

    profits = [_to_float(r.get("profit")) for r in wins]
    losses_neg = [_to_float(r.get("profit")) for r in losses]

    gross_profit = sum(profits)
    gross_loss = abs(sum(losses_neg))
    net_profit = gross_profit - gross_loss
    win_rate = (len(wins) / total * 100.0) if total else 0.0
    avg_win = (gross_profit / len(wins)) if wins else 0.0
    avg_loss = (gross_loss / len(losses)) if losses else 0.0

    if gross_loss > 0:
        profit_factor = gross_profit / gross_loss
    else:
        profit_factor = "N/A"

    largest_win = max(profits) if profits else 0.0
    largest_loss = min(losses_neg) if losses_neg else 0.0

    current_balance = 0.0
    for r in rows:
        bal = _to_float(r.get("balance"))
        if bal != 0.0:
            current_balance = bal

    # --- Advanced metrics ---

    # Net profit per trade (Expectancy).
    avg_profit_per_trade = (net_profit / total) if total else 0.0

    # Max Drawdown from the balance equity curve.
    balances = [_to_float(r.get("balance")) for r in rows]
    max_drawdown = 0.0
    peak = None
    for bal in balances:
        if peak is None or bal > peak:
            peak = bal
        if peak and bal < peak:
            dd = peak - bal
            if dd > max_drawdown:
                max_drawdown = dd
    max_drawdown = round(max_drawdown, 2)

    # Recovery Factor = Net Profit / Max Drawdown.
    if max_drawdown > 0:
        recovery_factor = round(net_profit / max_drawdown, 2)
    else:
        recovery_factor = "N/A"

    # Expectancy (same as average profit per trade) shown explicitly.
    expectancy = round(avg_profit_per_trade, 2)

    # Longest win / loss streaks (chronological order).
    def _parse_dt(row: dict) -> datetime:
        raw = row.get("datetime")
        if not raw:
            return datetime.min
        try:
            return datetime.strptime(str(raw), "%Y-%m-%d %H:%M:%S")
        except (ValueError, TypeError):
            return datetime.min

    ordered = sorted(rows, key=_parse_dt)
    longest_win_streak = 0
    longest_loss_streak = 0
    cur_win = 0
    cur_loss = 0
    for r in ordered:
        res = str(r.get("result", "")).strip().upper()
        if res == "WIN":
            cur_win += 1
            cur_loss = 0
            longest_win_streak = max(longest_win_streak, cur_win)
        elif res == "LOSS":
            cur_loss += 1
            cur_win = 0
            longest_loss_streak = max(longest_loss_streak, cur_loss)
        else:
            cur_win = 0
            cur_loss = 0

    # Average Risk/Reward (average win : average loss magnitude).
    if avg_loss > 0:
        avg_rr = round(avg_win / avg_loss, 2)
    else:
        avg_rr = "N/A"

    # Total volume traded.
    total_volume = sum(_to_float(r.get("volume")) for r in rows)

    return {
        "Total Trades": total,
        "Winning Trades": len(wins),
        "Losing Trades": len(losses),
        "Breakeven": len(breakeven),
        "Win Rate": f"{win_rate:.2f}%",
        "Profit Factor": profit_factor,
        "Gross Profit": round(gross_profit, 2),
        "Gross Loss": round(gross_loss, 2),
        "Net Profit": round(net_profit, 2),
        "Average Win": round(avg_win, 2),
        "Average Loss": round(avg_loss, 2),
        "Largest Win": round(largest_win, 2),
        "Largest Loss": round(largest_loss, 2),
        "BUY Trades": len(buys),
        "SELL Trades": len(sells),
        "Current Balance": round(current_balance, 2),
        "Expectancy": expectancy,
        "Average Profit/Trade": round(avg_profit_per_trade, 2),
        "Max Drawdown": max_drawdown,
        "Recovery Factor": recovery_factor,
        "Longest Win Streak": longest_win_streak,
        "Longest Loss Streak": longest_loss_streak,
        "Average R:R": avg_rr,
        "Total Volume": round(total_volume, 2),
    }


def print_statistics(csv_path: str = DEFAULT_CSV) -> None:
    """Print the trading statistics report."""

    logger = get_logger(__name__)
    rows = _read_rows(csv_path)

    if rows is None:
        logger.warning("statistics: %s not found; no report printed", csv_path)
        print("\n===== Trading Statistics =====\nNo trades recorded yet (logs/trades.csv missing).\n")
        return

    if not rows:
        logger.info("statistics: %s is empty", csv_path)
        print("\n===== Trading Statistics =====\nNo trades recorded yet (file is empty).\n")
        return

    stats = compute_statistics(rows)

    print("\n=========================")
    print("Trading Statistics")
    print("=========================")
    for label, value in stats.items():
        print(f"{label}: {value}")
    print("=========================\n")


if __name__ == "__main__":
    print_statistics()
