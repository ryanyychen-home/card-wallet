import calendar
import re

from .models import Transaction


ANNUAL_FEE = re.compile(
    r"\b(?:annual|yearly|membership)\b.*\bfee\b|\bfee\b.*\b(?:annual|yearly|membership)\b|\bCAPITAL ONE MEMBER FEE\b",
    re.IGNORECASE,
)


def update_expected_annual_fee(card):
    """Forecast from the newest confirmed fee, regardless of upload order."""
    if not card.annual_fee:
        return
    fee_dates = [
        row.posted_date or row.transaction_date
        for row in Transaction.objects.filter(
            statement__card=card, kind=Transaction.Kind.FEE, amount__gt=0,
        ).only("description", "posted_date", "transaction_date")
        if ANNUAL_FEE.search(row.description)
    ]
    if not fee_dates:
        return
    last_fee = max(fee_dates)
    # A February 29 posting forecasts to February 28 in a non-leap year.
    next_year = last_fee.year + 1
    next_fee = last_fee.replace(
        year=next_year,
        day=min(last_fee.day, calendar.monthrange(next_year, last_fee.month)[1]),
    )
    card.next_annual_fee_on = next_fee
    card.save(update_fields=["next_annual_fee_on"])
