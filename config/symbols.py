"""Symbol definitions (architecture scaffold)."""

from __future__ import annotations

from config.settings import SYMBOL


def default_symbol() -> str:
    """Return the default tradable symbol."""

    return SYMBOL

