"""Indicator calculations.

Provides EMA and RSI indicators required by the EMA+RSI strategy.
"""

from __future__ import annotations


def indicators_available() -> bool:
    """Return whether indicator implementations are available."""

    return True


def calculate_indicators(df):
    """Compute EMA20, EMA50 and RSI14 on a candles DataFrame.

    Args:
        df: pandas DataFrame with at least a "close" column.

    Returns:
        A new DataFrame (copy) with added columns: ema20, ema50, rsi14.

    Raises:
        ValueError: if df is None/empty or has no "close" column.
    """

    import pandas as pd  # lazy import to keep module lightweight

    if df is None or not isinstance(df, pd.DataFrame) or df.empty:
        raise ValueError("calculate_indicators: df must be a non-empty DataFrame")

    if "close" not in df.columns:
        raise ValueError("calculate_indicators: df must contain a 'close' column")

    out = df.copy()
    close = out["close"].astype("float64")

    # Exponential moving averages.
    out["ema20"] = close.ewm(span=20, adjust=False).mean()
    out["ema50"] = close.ewm(span=50, adjust=False).mean()

    # RSI (14) using Wilder's smoothing.
    period = 14
    delta = close.diff()
    gain = delta.clip(lower=0.0)
    loss = -delta.clip(upper=0.0)

    avg_gain = gain.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()
    avg_loss = loss.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()

    rs = avg_gain / avg_loss
    rsi = 100.0 - (100.0 / (1.0 + rs))
    # When avg_loss == 0 (no losses), RSI is defined as 100.
    rsi = rsi.where(avg_loss != 0.0, 100.0)
    out["rsi14"] = rsi

    return out
