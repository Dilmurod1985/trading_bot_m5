"""EMA + RSI strategy module (not implemented).

This file exists to define the project architecture.
No strategy logic is implemented.
"""

from __future__ import annotations


def strategy_name() -> str:
    """Return the strategy identifier."""

    return "ema_rsi"


def get_signal(df):
    """Generate EMA+RSI trading signal.

    Args:
        df: pandas DataFrame with at least columns ema20, ema50, rsi14.

    Returns:
        "BUY" for buy, "SELL" for sell, otherwise None.
    """

    from logger import get_logger

    logger = get_logger(__name__)

    try:
        import pandas as pd  # type: ignore
    except ImportError:  # pragma: no cover
        return None

    try:
        if df is None or not isinstance(df, pd.DataFrame) or df.empty:
            return None

        required_cols = {"ema20", "ema50", "rsi14"}
        if not required_cols.issubset(set(df.columns)):
            return None

        # Use only the last closed candle: typically the penultimate row.
        if len(df) < 2:
            return None

        last_row = df.iloc[-2]
        ema20 = last_row["ema20"]
        ema50 = last_row["ema50"]
        rsi14 = last_row["rsi14"]

        # Reject NaNs.
        if pd.isna(ema20) or pd.isna(ema50) or pd.isna(rsi14):
            return None

        ema20_f = float(ema20)
        ema50_f = float(ema50)
        rsi14_f = float(rsi14)

        signal = None
        if ema20_f > ema50_f and rsi14_f > 55.0:
            signal = "BUY"
        elif ema20_f < ema50_f and rsi14_f < 45.0:
            signal = "SELL"

        logger.info(
            "EMA+RSI get_signal: EMA20=%s EMA50=%s RSI14=%s signal=%s",
            ema20_f,
            ema50_f,
            rsi14_f,
            signal,
        )
        return signal
    except Exception:  # noqa: BLE001
        return None


