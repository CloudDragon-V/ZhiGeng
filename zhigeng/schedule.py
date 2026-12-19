"""Deterministic, restart-safe scheduling in China Standard Time."""
from datetime import datetime, timedelta, timezone

SHANGHAI = timezone(timedelta(hours=8), "Asia/Shanghai")


def now_shanghai():
    return datetime.now(SHANGHAI)


def _local(now):
    # Naive values are explicitly interpreted as Shanghai wall-clock time.
    return now.replace(tzinfo=SHANGHAI) if now.tzinfo is None else now.astimezone(SHANGHAI)


def _times(now, settings):
    result = []
    for label, key, default in (("morning", "morning_time", "08:00"), ("evening", "evening_time", "20:00")):
        try:
            h, m = map(int, settings.get(key, default).split(":"))
            moment = now.replace(hour=h, minute=m, second=0, microsecond=0)
        except (ValueError, AttributeError):
            h, m = map(int, default.split(":"))
            moment = now.replace(hour=h, minute=m, second=0, microsecond=0)
        result.append((moment, label))
    return sorted(result)


def due_slot(now, settings, completed_slots):
    if not settings.get("schedule_enabled", True):
        return None
    now = _local(now)
    past = [(time, label) for time, label in _times(now, settings) if time <= now]
    if not past:
        return None
    _, label = past[-1]
    key = f"{now:%Y-%m-%d}:{label}"
    return None if key in completed_slots else key


def next_run(now, settings):
    if not settings.get("schedule_enabled", True):
        return None
    now = _local(now)
    future = [time for time, _ in _times(now, settings) if time > now]
    if future:
        return future[0]
    return _times(now + timedelta(days=1), settings)[0][0]
