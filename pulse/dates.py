"""Reporting dates: the last full day of each file, the shared reporting week, comparison windows
and the holidays that make a quiet day normal.

Weeks run Monday to Sunday and are keyed by their Monday. "A year earlier" is the same window
364 days back, so it always covers the same weekdays (and copes with 53-week years)."""
from __future__ import annotations

from datetime import date, timedelta

NATIONAL_REGISTER_START = date(2012, 5, 28)  # business names moved to ASIC's national register; a Monday
YEAR = timedelta(days=364)
DAY = timedelta(days=1)
# A day with fewer registrations than this share of the median for that weekday looks truncated.
QUIET_SHARE = 0.3


def monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def easter(year: int) -> date:
    """Easter Sunday (Gregorian calendar; the anonymous algorithm)."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 19 * l) // 433
    month = (h + l - 7 * m + 90) // 25
    return date(year, month, (h + l - 7 * m + 33 * month + 19) % 32)


def holiday_season(d: date) -> bool:
    """24 December to 2 January, when registrations fall away."""
    return (d.month == 12 and d.day >= 24) or (d.month == 1 and d.day <= 2)


def quiet_day(d: date) -> bool:
    """National public holidays (and their Monday substitutes) and the holiday season."""
    if holiday_season(d):
        return True
    for month, day in ((1, 26), (4, 25)):  # Australia Day, Anzac Day
        h = date(d.year, month, day)
        if d == h or (month == 1 and h.weekday() >= 5 and d == h + timedelta(days=7 - h.weekday())):
            return True
    e = easter(d.year)
    return d in (e - 2 * DAY, e - DAY, e + DAY)  # Good Friday, Easter Saturday, Easter Monday


def last_full_day(daily: dict[date, int], upload_utc: date) -> tuple[date, list[str]]:
    """The last day a file covers completely, and notes on how it was chosen.

    The file's newest day is partial (the extract runs during the day), so the day before it is
    the last full day. Dates after the upload are bogus and ignored. If the chosen day is
    implausibly quiet for its weekday (and not a holiday), it is dropped too."""
    days = sorted(d for d in daily if d <= upload_utc + DAY)
    if not days:
        raise ValueError("no registrations on or before the upload date")
    through, notes = days[-1] - DAY, []
    for _ in range(2):
        same = [daily.get(through - timedelta(weeks=w), 0) for w in range(1, 9)]
        median = sorted(same)[len(same) // 2]
        if quiet_day(through) or daily.get(through, 0) >= QUIET_SHARE * median:
            break
        notes.append(f"{through} had {daily.get(through, 0)} registrations against a usual {median}; treated as partial")
        through -= DAY
    return through, notes


def reporting_week(throughs: list[date]) -> date:
    """Monday of the latest Monday-to-Sunday week that every source covers in full."""
    end = min(throughs)
    sunday = end - timedelta(days=(end.weekday() + 1) % 7)
    return sunday - 6 * DAY


def window(week_start: date, weeks: int) -> tuple[date, date]:
    """`weeks` whole weeks ending with the week that starts on week_start."""
    end = week_start + 6 * DAY
    return end - timedelta(weeks=weeks) + DAY, end


def year_ago(w: tuple[date, date]) -> tuple[date, date]:
    return w[0] - YEAR, w[1] - YEAR


def overlaps_holidays(w: tuple[date, date]) -> bool:
    d = w[0]
    while d <= w[1]:
        if holiday_season(d):
            return True
        d += DAY
    return False


def complete_months(through: date, n: int) -> list[date]:
    """First days of the last n calendar months that end on or before `through`."""
    last = date(through.year, through.month, 1)
    if (through + DAY).month == through.month:  # through is not a month end
        last = (last - DAY).replace(day=1)
    out = [last]
    while len(out) < n:
        out.append((out[-1] - DAY).replace(day=1))
    return out[::-1]


def next_monday(d: date) -> date:
    """d itself if it is a Monday, else the Monday after it."""
    return d if d.weekday() == 0 else monday(d) + timedelta(weeks=1)


def month_end(m: date) -> date:
    return (m.replace(day=1) + timedelta(days=32)).replace(day=1) - DAY


def months_from(start: date, through: date) -> list[date]:
    """First days of every whole calendar month that starts on or after `start` and ends on or before `through`."""
    m = start if start.day == 1 else month_end(start) + DAY
    out = []
    while month_end(m) <= through:
        out.append(m)
        m = month_end(m) + DAY
    return out
