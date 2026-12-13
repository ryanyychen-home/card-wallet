from decimal import Decimal
from datetime import date
import calendar

from django import forms
from django.contrib import messages
from django.http import Http404, HttpResponseBadRequest, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST
from .choice_categories import CUSTOMIZED_CASH_CHOICES

from .benefit_catalog import REVIEWED_ON, profile_for
from .benefit_comparison import compare_categories
from .benefit_cycles import recurring_period, renew_after_use
from datetime import timedelta
from .models import BenefitCreditState, Card


class CreditStateForm(forms.ModelForm):
    class Meta:
        model = BenefitCreditState
        fields = ["allowance", "used_amount", "period_start", "period_end", "expires_on", "used_on"]
        labels = {"allowance": "Your allowance · USD", "used_amount": "Already used · USD", "period_start": "Benefit period starts", "period_end": "Benefit period ends (inclusive)"}
        widgets = {name: forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d") for name in ["period_start", "period_end", "expires_on", "used_on"]}

    def clean(self):
        data = super().clean()
        if data.get("used_amount") is not None and data.get("allowance") is not None and data["used_amount"] > data["allowance"]:
            self.add_error("used_amount", "Used amount cannot exceed the allowance.")
        if data.get("period_start") and data.get("period_end") and data["period_start"] > data["period_end"]:
            self.add_error("period_end", "End date must be on or after start date.")
        return data


class ValuationForm(forms.Form):
    chase_cpp = forms.DecimalField(label="Chase points · cents each", min_value=Decimal("0.01"), max_value=Decimal("100.00"), max_digits=5, decimal_places=2)
    capital_one_cpp = forms.DecimalField(label="Capital One miles · cents each", min_value=Decimal("0.01"), max_value=Decimal("100.00"), max_digits=5, decimal_places=2)


def default_expiry(item, today):
    if item["frequency"] == "Monthly":
        return today.replace(day=calendar.monthrange(today.year, today.month)[1])
    return None


@never_cache
@require_http_methods(["GET"])
def benefits(request):
    valuations = ValuationForm({key: request.GET.get(key, "1.00") for key in ["chase_cpp", "capital_one_cpp"]})
    if not valuations.is_valid():
        return HttpResponseBadRequest("Choose point values between 0.01 and 100 cents, with at most two decimal places.")
    cards = list(Card.objects.filter(owner=request.user).prefetch_related("credit_states"))
    today = timezone.localdate()
    earning_rows, credits, profiles = [], [], []
    statement_remaining = other_remaining = Decimal("0.00")
    unverified = 0
    for card in cards:
        profile = profile_for(card)
        profiles.append({"card": card, "profile": profile})
        if not profile:
            continue
        for category, rate, detail in profile["rates"]:
            earning_rows.append({"category": category, "rate": rate, "detail": detail, "card": card, "source": profile["source"]})
        for category, rate, detail, expires in profile.get("promos", []):
            if today <= expires:
                earning_rows.append({"category": category, "rate": rate, "detail": detail, "card": card, "source": profile["source"]})
        states = {state.credit_key: state for state in card.credit_states.all()}
        for item in profile["credits"]:
            state = states.get(item["key"])
            allowance = state.allowance if state else Decimal(item["amount"])
            period = recurring_period(card, item, today)
            current = state is not None and state.period_start <= today <= state.period_end
            if period and state and state.period_end < today:
                state = None  # A new recurring period starts unused.
                current = False
            entry = item["key"].endswith("-entry")
            expires_on = period[1] if period else state.expires_on if state else None
            if entry:
                expires_on = None if not state or state.used_amount == 0 else renew_after_use(state.used_on)
            expired = not entry and expires_on is not None and expires_on <= today
            inactive = state is not None and not current
            forfeited = current and item["key"] == "csp-doordash" and state.used_amount > 0
            remaining = Decimal("0.00") if forfeited or expired or inactive else state.remaining if state else allowance
            if current:
                if item["kind"] == "Statement credit":
                    statement_remaining += remaining
                else:
                    other_remaining += remaining
            else:
                unverified += 1
            usage = "unused"
            if state:
                usage = "unused" if state.used_amount == 0 else "full" if state.used_amount == state.allowance else "partial"
            credits.append({**item, "card": card, "state": state, "current": current, "usage": usage,
                            "allowance": allowance,
                            "remaining": remaining, "forfeited": forfeited and state.used_amount < state.allowance,
                            "expires_on": expires_on, "expired": expired, "inactive": inactive,
                            "entry": entry, "automatic_expiry": bool(period) or entry,
                            "used_on": state.used_on if state else None,
                            "date_label": "Renews on" if state and state.used_amount > 0 else "Expires on",
                            "date_na": entry and (not state or state.used_amount == 0),
                            "manual_reset": current and state.period_start == date.min and state.period_end == date.max})
    return render(request, "wallet/benefits.html", {
        "earning_rows": sorted(earning_rows, key=lambda r: (r["category"], r["card"].name)), "credits": credits,
        "profiles": profiles, "statement_remaining": statement_remaining, "other_remaining": other_remaining,
        "unverified": unverified, "reviewed_on": REVIEWED_ON,
        "category_comparisons": compare_categories(earning_rows, **valuations.cleaned_data),
        "valuation_form": valuations, "category_search": request.GET.get("category", "")[:100],
        "choice_cards": [card for card in cards if card.is_customized_cash],
        "choice_categories": CUSTOMIZED_CASH_CHOICES,
    })


@require_POST
def choice_category(request, pk):
    card = get_object_or_404(Card, pk=pk, owner=request.user)
    if not card.is_customized_cash:
        raise Http404
    selected = request.POST.get("choice_category", "")
    if selected and selected not in dict(CUSTOMIZED_CASH_CHOICES):
        return HttpResponseBadRequest("Choose a listed rewards category.")
    card.choice_category = selected
    card.save(update_fields=["choice_category"])
    return redirect("wallet:benefits")


@never_cache
@require_http_methods(["GET", "POST"])
def credit_balance(request, pk, credit_key):
    card = get_object_or_404(Card, pk=pk, owner=request.user)
    profile = profile_for(card)
    item = next((c for c in profile["credits"] if c["key"] == credit_key), None) if profile else None
    if item is None:
        raise Http404("Credit not found for this card.")
    state = BenefitCreditState.objects.filter(card=card, credit_key=credit_key).first()
    if request.method == "POST" and "usage_status" in request.POST:
        status = request.POST["usage_status"]
        if status not in {"unused", "partial", "full"}:
            return HttpResponseBadRequest("Choose unused, partly used, or fully used.")
        allowance = state.allowance if state else Decimal(item["amount"])
        used = "0.00" if status == "unused" else allowance if status == "full" else request.POST.get("used_amount", "")
        today = timezone.localdate()
        period = recurring_period(card, item, today)
        entry = credit_key.endswith("-entry")
        used_on = request.POST.get("used_on") or (state.used_on if state else None) or today if status != "unused" else None
        # Quick tracking persists until the user resets it. Never assume an
        # issuer reset/eligibility date from a card anniversary or upload.
        form = CreditStateForm({"allowance": allowance, "used_amount": used,
                                "period_start": period[0] if period else date.min,
                                "period_end": period[1]-timedelta(days=1) if period else date.max,
                                "used_on": used_on,
                                "expires_on": period[1] if period else None if entry else request.POST.get("expires_on", state.expires_on if state else None)})
        if form.is_valid():
            if status == "partial" and not 0 < form.cleaned_data["used_amount"] < allowance:
                return HttpResponseBadRequest("For partly used, enter an amount between zero and the allowance.")
            saved, _ = BenefitCreditState.objects.update_or_create(card=card, credit_key=credit_key, defaults=form.cleaned_data)
            if request.headers.get("Accept") == "application/json":
                forfeited = credit_key == "csp-doordash" and saved.used_amount > 0
                expired = saved.expires_on is not None and saved.expires_on <= today
                renewal = period[1] if period else renew_after_use(saved.used_on) if entry and saved.used_amount > 0 else saved.expires_on
                return JsonResponse({"saved": True, "remaining": str(Decimal("0.00") if forfeited or expired else saved.remaining),
                                     "forfeited": forfeited and saved.used_amount < saved.allowance, "expired": expired,
                                     "credit_date": renewal.isoformat() if renewal else "", "used_on": saved.used_on.isoformat() if saved.used_on else "",
                                     "date_label": "Renews on" if saved.used_amount > 0 else "Expires on", "date_na": entry and saved.used_amount == 0})
            messages.success(request, "Benefit usage saved.")
            return redirect("wallet:benefits")
        return HttpResponseBadRequest("Enter a valid used amount that does not exceed the allowance.")
    initial = {"allowance": item["amount"]} if state is None else None
    if state and state.period_start == date.min and state.period_end == date.max:
        initial = {"period_start": None, "period_end": None}
    form = CreditStateForm(request.POST if request.method == "POST" else None, instance=state, initial=initial)
    if request.method == "POST" and form.is_valid():
        BenefitCreditState.objects.update_or_create(card=card, credit_key=credit_key, defaults=form.cleaned_data)
        messages.success(request, "Credit balance updated for the benefit period you entered.")
        return redirect("wallet:benefits")
    return render(request, "wallet/credit_balance.html", {"card": card, "credit": item, "form": form})
