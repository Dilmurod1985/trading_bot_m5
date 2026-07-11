"""Miscellaneous helper utilities (architecture scaffold)."""

from __future__ import annotations

from typing import Any, Dict


def as_dict(**kwargs: Any) -> Dict[str, Any]:
    """Convert keyword arguments to a dictionary."""

    return dict(kwargs)

