"""Reporting dates: last full days, the shared week, 364-day comparisons, holidays and months."""
from datetime import date, timedelta

from pulse import dates as cal

D = date.fromisoformat


def test_easter_and_quiet_days():
    assert [cal.easter(y) for y in (2024, 2026, 2027)] == [D("2024-03-31"), D("2026-04-05"), D("2027-03-28")]
    quiet = ["2026-12-25", "2027-01-02", "2026-01-26", "2025-01-27", "2026-04-03", "2026-04-04", "2026-04-06", "2026-04-25"]
    assert all(cal.quiet_day(D(d)) for d in quiet)
    assert not any(cal.quiet_day(D(d)) for d in ["2026-03-03", "2026-12-23", "2027-01-03", "2025-01-28"])


def test_last_full_day():
    weekday = {0: 1500, 1: 1800, 2: 1600, 3: 1400, 4: 1200, 5: 500, 6: 250}
    days = {D("2026-10-01") + timedelta(days=i): 0 for i in range(80)}
    daily = {d: weekday[d.weekday()] for d in days if d <= D("2026-12-17")}
    daily[D("2026-12-18")] = 22            # the upload day: partial
    daily[D("2027-06-01")] = 1             # a bogus future date
    assert cal.last_full_day(daily, D("2026-12-17")) == (D("2026-12-17"), [])
    daily[D("2026-12-17")] = 100           # the last day looks truncated: step back
    through, notes = cal.last_full_day(daily, D("2026-12-17"))
    assert through == D("2026-12-16") and len(notes) == 1
    xmas = {d - timedelta(days=365): v for d, v in daily.items()}  # same pattern a year earlier
    xmas[D("2025-12-25")] = 30             # quiet, but Christmas: kept
    xmas[D("2025-12-26")] = 9
    assert cal.last_full_day(xmas, D("2025-12-25"))[0] == D("2025-12-25")


def test_reporting_week_and_windows():
    # business names run to Thursday, companies to Sunday: the shared week ends that Sunday
    assert cal.reporting_week([D("2026-12-17"), D("2026-12-13")]) == D("2026-12-07")
    assert cal.reporting_week([D("2026-12-12")]) == D("2026-11-30")      # a Saturday: week not complete
    cur = cal.window(D("2026-12-07"), 4)
    assert cur == (D("2026-11-16"), D("2026-12-13"))
    assert cal.year_ago(cur) == (D("2025-11-17"), D("2025-12-14"))       # same weekdays, 364 days back
    assert not cal.overlaps_holidays(cur)


def test_53_week_year():
    # ISO 2026 has 53 weeks (W53 = 28 Dec 2026 to 3 Jan 2027). Monday keys and 364-day windows
    # keep every comparison on Mondays without special cases.
    mondays = [D("2025-12-29") + timedelta(weeks=i) for i in range(54)]
    assert mondays[-1] == D("2027-01-04") and all(m.weekday() == 0 for m in mondays)
    assert cal.year_ago(cal.window(D("2027-01-04"), 1)) == (D("2026-01-05"), D("2026-01-11"))
    assert cal.overlaps_holidays(cal.window(D("2026-12-28"), 1))
    assert cal.overlaps_holidays(cal.window(D("2027-01-04"), 4))


def test_months():
    assert cal.complete_months(D("2026-12-13"), 3) == [D("2026-09-01"), D("2026-10-01"), D("2026-11-01")]
    assert cal.complete_months(D("2026-11-30"), 1) == [D("2026-11-01")]
    assert cal.months_from(D("2012-05-28"), D("2012-08-30")) == [D("2012-06-01"), D("2012-07-01")]
    assert cal.months_from(D("2025-12-01"), D("2025-12-31")) == [D("2025-12-01")]
    assert cal.next_monday(D("2025-12-17")) == D("2025-12-22") and cal.next_monday(D("2025-12-22")) == D("2025-12-22")
