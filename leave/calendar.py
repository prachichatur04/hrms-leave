"""Working-day calculation. Saturdays, Sundays and company holidays are non-working (report §5)."""
from datetime import date, timedelta
from typing import Iterable

from django.utils import timezone


def today() -> date:
    """Today in the organization's timezone (settings.TIME_ZONE / APP_TIMEZONE)."""
    return timezone.localdate()


def daterange(start: date, end: date) -> Iterable[date]:
    for offset in range((end - start).days + 1):
        yield start + timedelta(days=offset)


def is_weekend(day: date) -> bool:
    return day.weekday() >= 5


def count_working_days(start: date, end: date, holidays: set[date]) -> int:
    """Pure function: full working days in [start, end] inclusive."""
    if end < start:
        return 0
    return sum(1 for d in daterange(start, end) if not is_weekend(d) and d not in holidays)


def holidays_between(start: date, end: date) -> dict[date, str]:
    from leave.models import Holiday

    return dict(Holiday.objects.filter(date__range=(start, end)).values_list("date", "name"))


def working_days(start: date, end: date) -> int:
    return count_working_days(start, end, set(holidays_between(start, end)))
