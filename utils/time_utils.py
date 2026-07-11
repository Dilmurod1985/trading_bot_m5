"""Time utilities (architecture scaffold)."""

from __future__ import annotations

import datetime as _dt


def utc_now() -> _dt.datetime:
    """Return current UTC time."""

    return _dt.datetime.now(tz=_dt.timezone.utc)

