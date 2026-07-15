"""Risk manager.

Provides risk-based position sizing: given a stop-loss distance and a target
risk percentage of account balance, it computes a broker-normalized lot size.
"""

from __future__ import annotations

import math
from typing import Optional

import MetaTrader5 as mt5

from config.settings import RISK_PERCENT, MAX_LOT
from logger import get_logger


def _step_decimals(volume_step: float) -> int:
    """Return the number of decimal places implied by a volume step."""

    step_str = repr(float(volume_step))
    if "e" in step_str.lower() or "." not in step_str:
        # Handle values like 1e-05 or integers conservatively.
        if volume_step >= 1:
            return 0
        return 2
    return len(step_str.split(".")[1])


def calculate_lot(
    symbol: str,
    stop_loss_points: float,
    risk_percent: Optional[float] = None,
    logger: Optional[object] = None,
) -> float:
    """Calculate a broker-normalized lot size based on account risk.

    Sizing model:
        risk_amount   = balance * risk_percent / 100
        sl_distance   = stop_loss_points * point
        loss_per_lot  = (sl_distance / tick_size) * tick_value
        raw_lot       = risk_amount / loss_per_lot

    The result is normalized to volume_step and clamped to
    [volume_min, volume_max]. On any failure the broker minimum volume is
    returned so trading can still proceed safely.

    Args:
        symbol: Trading symbol (e.g. "EURUSD").
        stop_loss_points: Stop-loss distance in points.
        risk_percent: Percent of balance to risk. Defaults to RISK_PERCENT.
        logger: Optional logger.

    Returns:
        A valid, normalized lot size (float).
    """

    if logger is None:
        logger = get_logger(__name__)

    if risk_percent is None:
        risk_percent = RISK_PERCENT

    def _minimum_volume(reason: str) -> float:
        info_min = mt5.symbol_info(symbol)
        vmin = float(getattr(info_min, "volume_min", 0.01) or 0.01) if info_min else 0.01
        logger.warning("calculate_lot: %s -> falling back to minimum volume=%s", reason, vmin)
        return vmin

    account = mt5.account_info()
    if account is None:
        return _minimum_volume("account_info returned None")
    balance = float(account.balance)

    info = mt5.symbol_info(symbol)
    if info is None:
        return _minimum_volume("symbol_info returned None")

    point = float(getattr(info, "point", 0) or 0)
    tick_value = float(getattr(info, "trade_tick_value", 0) or 0)
    tick_size = float(getattr(info, "trade_tick_size", 0) or 0)
    volume_min = float(getattr(info, "volume_min", 0.01) or 0.01)
    volume_max = float(getattr(info, "volume_max", 0.0) or 0.0)
    volume_step = float(getattr(info, "volume_step", 0.01) or 0.01)

    try:
        sl_points = float(stop_loss_points)
    except (TypeError, ValueError):
        return _minimum_volume("invalid stop_loss_points")

    if point <= 0 or tick_size <= 0 or tick_value <= 0 or sl_points <= 0:
        return _minimum_volume("invalid symbol/SL parameters")

    risk_amount = balance * (float(risk_percent) / 100.0)
    sl_distance = sl_points * point
    loss_per_lot = (sl_distance / tick_size) * tick_value
    if loss_per_lot <= 0:
        return _minimum_volume("computed loss_per_lot <= 0")

    raw_lot = risk_amount / loss_per_lot

    # Normalize down to the nearest volume step.
    if volume_step > 0:
        normalized = math.floor(raw_lot / volume_step) * volume_step
    else:
        normalized = raw_lot

    normalized = round(normalized, max(_step_decimals(volume_step), 2))

    # Clamp to broker limits (never below min, never above max).
    if normalized < volume_min:
        normalized = volume_min
    if volume_max > 0 and normalized > volume_max:
        normalized = volume_max

    # Hard safety cap: never exceed MAX_LOT regardless of the risk calculation.
    if MAX_LOT > 0 and normalized > MAX_LOT:
        logger.info(
            "Calculated lot %.2f exceeds MAX_LOT %.2f. Using %.2f",
            normalized,
            MAX_LOT,
            MAX_LOT,
        )
        normalized = MAX_LOT

    logger.info(
        "calculate_lot: balance=%s risk_percent=%s risk_amount=%s sl_points=%s "
        "loss_per_lot=%s raw_lot=%s normalized_lot=%s (min=%s max=%s step=%s)",
        balance,
        risk_percent,
        risk_amount,
        sl_points,
        loss_per_lot,
        raw_lot,
        normalized,
        volume_min,
        volume_max,
        volume_step,
    )

    return float(normalized)


class RiskManager:
    """Facade for risk-related operations."""

    def __init__(self) -> None:
        self._enabled = True

    def is_enabled(self) -> bool:
        """Return whether risk management is enabled."""

        return self._enabled

    def calculate_lot(
        self,
        symbol: str,
        stop_loss_points: float,
        risk_percent: Optional[float] = None,
        logger: Optional[object] = None,
    ) -> float:
        """Instance wrapper around the module-level calculate_lot()."""

        return calculate_lot(symbol, stop_loss_points, risk_percent, logger)
