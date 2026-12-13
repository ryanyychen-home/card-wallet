import calendar
from collections import defaultdict
from datetime import date
from decimal import Decimal

from django import forms
from django.contrib.auth.decorators import login_not_required
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from .choice_categories import CUSTOMIZED_CASH_CHOICES
from .models import Card, MerchantCategoryRule, Transaction
from .reward_catalog import CARDS, CARD_BY_SLUG, REVIEWED_ON
from .reward_simulation import simulate


class WhatIfForm(forms.Form):
    candidate = forms.ChoiceField(label="Try this credit card")
    card = forms.ChoiceField(label="Spending from", required=False)
    month = forms.ChoiceField(label="Month shortcut", required=False)
    start_date = forms.DateField(label="Start date", required=False, input_formats=["%Y-%m-%d"], widget=forms.DateInput(attrs={"type": "date", "min": "1900-01-01", "max": "2100-12-31"}))
    end_date = forms.DateField(label="End date", required=False, input_formats=["%Y-%m-%d"], widget=forms.DateInput(attrs={"type": "date", "min": "1900-01-01", "max": "2100-12-31"}))
    cpp = forms.DecimalField(label="Point / mile value · cents each", min_value=Decimal("0.01"), max_value=100, max_digits=5, decimal_places=2, widget=forms.NumberInput(attrs={"step": "0.01"}))
    portal = forms.ChoiceField(label="Travel bookings", choices=[("recorded", "Use booking channels identifiable in statements"), ("eligible", "Assume recognizable flights/hotels/rentals use this card's portal")])
    apple_pay = forms.ChoiceField(label="Apple Card payment method", choices=[("none", "Assume physical card / card number"), ("all", "Assume Apple Pay wherever modeled")])
    prime = forms.ChoiceField(label="Prime Visa membership", choices=[("yes", "Eligible Prime membership"), ("no", "No eligible Prime membership")])
    bofa_category = forms.ChoiceField(label="Customized Cash 3% category", choices=CUSTOMIZED_CASH_CHOICES)
    bilt_category = forms.ChoiceField(label="Bilt Obsidian 3x category", choices=[("dining", "Dining"), ("groceries", "Groceries")])
    cap_history = forms.ChoiceField(label="Bonus cap headroom", choices=[("imported", "Use earlier imported spending in the same year"), ("fresh", "Start with unused caps at the beginning of this range")])

    def __init__(self, params, *, cards, months):
        groups = defaultdict(list)
        for item in CARDS:
            groups[item.issuer].append((item.slug, item.name))
        defaults = dict(candidate="capital-one-savor", card="", month=months[0].strftime("%Y-%m") if months else "", start_date="", end_date="", cpp="1.00", portal="recorded", apple_pay="none", prime="yes", bofa_category="online_shopping", bilt_category="dining", cap_history="imported")
        super().__init__({**defaults, **{key: params.get(key) for key in self.base_fields if key in params}})
        self.fields["candidate"].choices = list(groups.items())
        self.fields["card"].choices = [("", "All saved cards")] + [(str(item.pk), f"{item.get_issuer_display()} · {item.name} · {item.last_four}") for item in cards]
        self.fields["month"].choices = [("", "All dates")] + [(month.strftime("%Y-%m"), month.strftime("%B %Y")) for month in months]

    def clean(self):
        data = super().clean()
        start, end = data.get("start_date"), data.get("end_date")
        if start and end and end < start:
            self.add_error("end_date", "End date must be on or after start date.")
        for name in ["start_date", "end_date"]:
            if data.get(name) and not 1900 <= data[name].year <= 2100:
                self.add_error(name, "Choose a year between 1900 and 2100.")
        return data


def analysis_context(params, cards, months, rows_factory, overrides):
    form = WhatIfForm(params, cards=cards, months=months)
    result = candidate = start = end = None
    if form.is_valid():
        data = form.cleaned_data
        candidate = CARD_BY_SLUG[data["candidate"]]
        rows = list(rows_factory(data["card"]))
        first = min((row["transaction_date"] for row in rows), default=None)
        last = max((row["transaction_date"] for row in rows), default=None)
        start, end = data["start_date"], data["end_date"]
        if not start and not end and data["month"]:
            start = date.fromisoformat(data["month"]+"-01")
            end = start.replace(day=calendar.monthrange(start.year, start.month)[1])
        else:
            start, end = start or first, end or last
        if start and end and end < start:
            # An open range beyond the imported history contains no activity.
            end = start if data["start_date"] else end
            start = end if data["end_date"] else start
        if start:
            rows = [row for row in rows if row["transaction_date"] >= date(start.year, 1, 1)]
        result = simulate(rows, candidate, data, start, end, overrides)
    return {"what_if_form": form, "candidate": candidate, "estimate": result, "period_start": start, "period_end": end, "catalog_count": len(CARDS), "reviewed_on": REVIEWED_ON}


@never_cache
@require_GET
def what_if(request):
    cards = list(Card.objects.filter(owner=request.user))
    rows = Transaction.objects.filter(statement__card__owner=request.user)
    months = list(rows.dates("transaction_date", "month", order="DESC"))
    def source(card_id):
        scoped = rows.filter(statement__card_id=card_id) if card_id else rows
        return scoped.values("pk", "transaction_date", "description", "kind", "amount").iterator()
    overrides = dict(MerchantCategoryRule.objects.filter(owner=request.user).values_list("merchant_key", "category"))
    return render(request, "wallet/what_if.html", analysis_context(request.GET, cards, months, source, overrides))


@login_not_required
@never_cache
@require_GET
def what_if_preview(request):
    from .demo import sample_cards, sample_transactions
    from .spending import merchant_key
    rows = sample_transactions()
    cards = sample_cards()
    months = sorted({row["transaction_date"].replace(day=1) for row in rows}, reverse=True)
    def source(card_id):
        return [row for row in rows if not card_id or str(row["card_pk"]) == card_id]
    overrides = {merchant_key(row["description"]): row["category"] for row in rows}
    context = analysis_context(request.GET, cards, months, source, overrides)
    context["preview_mode"] = True
    return render(request, "wallet/what_if.html", context)
