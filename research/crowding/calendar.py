"""NYSE regular-session calendar (holidays + 1:00 pm early closes), times in UTC.

Built-in table, checked against `exchange_calendars` (XNYS) for 2024-2026. Dates outside COVERED_YEARS raise, so
a run can never silently assume a full day. Extra closures/early closes can be passed in via config overrides.
"""
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

import pandas as pd

ET = ZoneInfo("America/New_York")
UTC = ZoneInfo("UTC")
COVERED_YEARS = (2024, 2025, 2026)

HOLIDAYS = {
    "2024-01-01", "2024-01-15", "2024-02-19", "2024-03-29", "2024-05-27", "2024-06-19", "2024-07-04", "2024-09-02",
    "2024-11-28", "2024-12-25",
    "2025-01-01", "2025-01-09", "2025-01-20", "2025-02-17", "2025-04-18", "2025-05-26", "2025-06-19", "2025-07-04",
    "2025-09-01", "2025-11-27", "2025-12-25",
    "2026-01-01", "2026-01-19", "2026-02-16", "2026-04-03", "2026-05-25", "2026-06-19", "2026-07-03", "2026-09-07",
    "2026-11-26", "2026-12-25",
}
EARLY_CLOSES = {
    "2024-07-03", "2024-11-29", "2024-12-24",
    "2025-07-03", "2025-11-28", "2025-12-24",
    "2026-11-27", "2026-12-24",
}


class Calendar:
    def __init__(self, extra_holidays=(), extra_early=()):
        self.holidays = HOLIDAYS | set(extra_holidays)
        self.early = EARLY_CLOSES | set(extra_early)
        self.extra = set(extra_holidays) | set(extra_early)

    def _check(self, d):
        if int(d[:4]) not in COVERED_YEARS and d not in self.extra:
            raise ValueError(f"{d}: outside the built-in NYSE calendar {COVERED_YEARS}; add a config override")

    def is_session(self, d):
        self._check(d)
        return date.fromisoformat(d).weekday() < 5 and d not in self.holidays

    def is_early(self, d):
        return d in self.early

    def open_close(self, d):
        """(open_utc, close_utc) pandas Timestamps for session date d (YYYY-MM-DD)."""
        if not self.is_session(d):
            raise ValueError(f"{d} is not an NYSE session")
        day = date.fromisoformat(d)
        o = datetime.combine(day, time(9, 30), ET)
        c = datetime.combine(day, time(13, 0) if self.is_early(d) else time(16, 0), ET)
        return pd.Timestamp(o).tz_convert("UTC"), pd.Timestamp(c).tz_convert("UTC")


def et_hm(ts):
    """'HH:MM' in New York time for a UTC timestamp."""
    return pd.Timestamp(ts).tz_convert(ET).strftime("%H:%M")


def et_minutes(ts):
    t = pd.Timestamp(ts).tz_convert(ET)
    return t.hour * 60 + t.minute
