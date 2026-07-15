"""Time utilities.

Contains helpers for working with candle timestamps.
"""

from __future__ import annotations

import datetime as _dt
from typing import Any, Optional


def utc_now() -> _dt.datetime:
    """Return current UTC time."""

    return _dt.datetime.now(tz=_dt.timezone.utc)


# In-memory state: last processed bar timestamp (UTC).
_LAST_PROCESSED_BAR_TS: Optional[int] = None


def _extract_last_candle_time(df: Any) -> _dt.datetime:
    """Extract the timestamp of the last candle from a DataFrame.

    Supports both datetime64 and epoch-like numeric values.
    """

    # Lazy import to keep this module lightweight.
    # pandas is expected in the runtime environment.
    import pandas as pd  # type: ignore

    if df is None:
        raise ValueError("df is None")

    if not hasattr(df, "columns"):
        raise TypeError("df must be a pandas.DataFrame")

    # Prefer common timestamp column names.
    candidates = ["time", "timestamp", "date", "datetime", "time_close"]
    col = next((c for c in candidates if c in df.columns), None)
    if col is None:
        # Fallback: if there's exactly one datetime-like column, use it.
        datetime_cols = [
            c
            for c in df.columns
            if pd.api.types.is_datetime64_any_dtype(df[c])
        ]
        if len(datetime_cols) == 1:
            col = datetime_cols[0]
        else:
            raise KeyError(
                "Could not find a timestamp column in df. Expected one of "
                f"{candidates}"
            )

    last_val = df[col].iloc[-1]

    # Convert to datetime.
    if pd.api.types.is_datetime64_any_dtype(df[col]):
        # Ensure tz-aware in UTC.
        ts = pd.to_datetime(last_val, utc=True).to_pydatetime()
        return ts

    # Numeric fallback (epoch seconds or milliseconds).
    if isinstance(last_val, (int, float)):
        # Heuristic: ms if too large.
        epoch = float(last_val)
        if epoch > 10_000_000_000:  # > ~2286 in seconds => treat as ms
            epoch /= 1000.0
        return _dt.datetime.fromtimestamp(epoch, tz=_dt.timezone.utc)

    # String fallback.
    ts = pd.to_datetime(last_val, utc=True).to_pydatetime()
    return ts


def is_new_bar(df: Any) -> bool:
    """Return True only once per new candle.

    State is kept only in memory (no files) for the lifetime of the
    running process.

    Args:
        df: DataFrame with candle data. Must contain a timestamp column.

    Returns:
        True if the last candle has not been processed yet, otherwise False.
    """

    global _LAST_PROCESSED_BAR_TS

    last_dt = _extract_last_candle_time(df)
    # Use integer UTC seconds to avoid microsecond jitter.
    last_ts = int(last_dt.timestamp())

    if _LAST_PROCESSED_BAR_TS is None:
        _LAST_PROCESSED_BAR_TS = last_ts
        return True

    if last_ts == _LAST_PROCESSED_BAR_TS:
        return False

    _LAST_PROCESSED_BAR_TS = last_ts
    return True


