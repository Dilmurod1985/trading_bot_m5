"""Risk manager (architecture scaffold).

Risk management is intentionally not implemented.
"""

from __future__ import annotations


class RiskManager:
    """Facade for risk-related operations (not implemented)."""

    def __init__(self) -> None:
        self._enabled = False

    def is_enabled(self) -> bool:
        """Return whether risk management is enabled."""

        return self._enabled

