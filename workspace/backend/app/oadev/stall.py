"""Stall rules (OAdev fork, prototype 3). Pure functions, no DB.

Decisions (2026-11-24): requested 24h, accepted (not started) 24h,
in_progress 72h; remind every 24h, at most 3 times, then escalate to the
owners once and stop. Global constants (Q5); the environment can shrink them
for acceptance runs / ops (hours may be fractional):

    OADEV_STALL_HOURS="requested=24,accepted=24,in_progress=72"
    OADEV_REMIND_INTERVAL_HOURS=24
    OADEV_REMIND_MAX=3
"""

import os
from datetime import datetime, timedelta, timezone
from typing import Optional

DEFAULT_STALL_HOURS = {"requested": 24.0, "accepted": 24.0, "in_progress": 72.0}
DEFAULT_INTERVAL_HOURS = 24.0
DEFAULT_MAX_REMINDERS = 3


def stall_hours() -> dict:
    raw = os.environ.get("OADEV_STALL_HOURS")
    out = dict(DEFAULT_STALL_HOURS)
    if raw:
        for part in raw.split(","):
            key, _, value = part.partition("=")
            if key.strip() in out and value.strip():
                out[key.strip()] = float(value)
    return out


def interval() -> timedelta:
    return timedelta(hours=float(os.environ.get("OADEV_REMIND_INTERVAL_HOURS", DEFAULT_INTERVAL_HOURS)))


def max_reminders() -> int:
    return int(os.environ.get("OADEV_REMIND_MAX", DEFAULT_MAX_REMINDERS))


def _aware(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def is_stalled(a, now: datetime) -> bool:
    """Has the assignment sat in a watched state past its threshold?"""
    hours = stall_hours().get(a.status)
    since = _aware(a.last_transition_at)
    return hours is not None and since is not None and now - since >= timedelta(hours=hours)


def next_step(a, now: datetime) -> Optional[str]:
    """What the runner should do now: 'remind', 'escalate' or None."""
    if not is_stalled(a, now) or a.escalated_at is not None:
        return None
    last = _aware(a.last_reminded_at)
    due = last is None or now - last >= interval()
    if not due:
        return None
    return "remind" if (a.remind_count or 0) < max_reminders() else "escalate"
