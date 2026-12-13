"""Estimate the next statement date from recent confirmed closing dates."""
import calendar
from datetime import date, timedelta


def next_statement_closing(closing_dates, today):
    recent = sorted(set(closing_dates), reverse=True)[:6]
    if not recent:
        return None
    latest = recent[0]
    if latest == date.max:
        return None
    # Scoring against each month's length recovers a 29th/30th/31st schedule
    # when February or a 30-day month temporarily shortened the cycle.
    def score(day):
        matches = [observed.day == min(day, calendar.monthrange(observed.year, observed.month)[1]) for observed in recent]
        return sum(matches), matches[0], -abs(day-latest.day), -day
    closing_day = max(range(1, 32), key=score)
    earliest = max(today, latest+timedelta(days=1))
    year, month = earliest.year, earliest.month
    candidate = date(year, month, min(closing_day, calendar.monthrange(year, month)[1]))
    if candidate < earliest:
        if year == 9999 and month == 12:
            return None
        year, month = (year+1, 1) if month == 12 else (year, month+1)
        candidate = date(year, month, min(closing_day, calendar.monthrange(year, month)[1]))
    return candidate
