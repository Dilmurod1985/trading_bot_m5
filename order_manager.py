"""Order manager (architecture scaffold).

No order placement logic is implemented.
"""

from __future__ import annotations


class OrderManager:
    """Facade for order-related operations (not implemented)."""

    def __init__(self) -> None:
        self._enabled = False

    def is_enabled(self) -> bool:
        """Return whether order management is enabled."""

        return self._enabled

