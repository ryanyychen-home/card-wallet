import calendar
from datetime import date, timedelta


ANNUAL_TRAVEL = {"csp-hotel", "vx-travel"}


def anniversary(day, year):
    return day.replace(year=year, day=min(day.day, calendar.monthrange(year, day.month)[1]))


def recurring_period(card, item, today):
    if item["frequency"] == "Monthly":
        start = today.replace(day=1)
        end = (start + timedelta(days=32)).replace(day=1)
        return start, end
    if item["key"] in ANNUAL_TRAVEL and card.opened_on and card.opened_on <= today:
        start = anniversary(card.opened_on, today.year)
        if start > today:
            start = anniversary(card.opened_on, today.year-1)
        return start, anniversary(card.opened_on, start.year+1)
    return None


def renew_after_use(used_on):
    return anniversary(used_on, used_on.year+4) if used_on else None
