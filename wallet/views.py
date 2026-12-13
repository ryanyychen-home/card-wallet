from django.contrib import messages
from django.contrib.auth.decorators import login_not_required
from django.db.models import Count, Sum, Prefetch
from django.utils import timezone
from django.core.paginator import Paginator
from django.http import Http404, HttpResponseBadRequest, JsonResponse
from django.utils.http import url_has_allowed_host_and_scheme
from datetime import date
from urllib.parse import urlencode
import re
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from .forms import CardForm
from .demo import preview_context
from .models import Card, Statement, Transaction, MerchantCategoryRule
from .statement_schedule import next_statement_closing
from .spending import CATEGORY_CHOICES, merchant_key, merchant_name, resolved_category, spending_category, spending_summary


@login_not_required
@never_cache
@require_http_methods(["GET"])
def preview(request):
    return render(request, "wallet/preview.html", preview_context(request.GET))


@never_cache
@require_http_methods(["GET"])
def dashboard(request):
    cards = Card.objects.filter(owner=request.user)
    totals = cards.aggregate(
        annual_fees=Sum("annual_fee"), total_credit_limit=Sum("credit_limit"),
        card_count=Count("pk"), known_limits=Count("credit_limit"),
    )
    cards = list(cards.prefetch_related(Prefetch(
        "statements", queryset=Statement.objects.only("card_id", "period_end").order_by("-period_end")[:6],
        to_attr="recent_statements",
    )))
    today = timezone.localdate()
    for card in cards:
        card.next_statement_closing_on = next_statement_closing(
            [statement.period_end for statement in card.recent_statements], today,
        )
    return render(request, "wallet/dashboard.html", {
        "cards": cards,
        "annual_fees": totals["annual_fees"] or 0,
        "total_credit_limit": totals["total_credit_limit"] or 0,
        "missing_credit_limits": totals["card_count"] - totals["known_limits"],
    })


@never_cache
@require_http_methods(["GET", "POST"])
def card_form(request, pk=None):
    # Always scope lookups to the authenticated owner, including POST requests.
    card = get_object_or_404(Card, pk=pk, owner=request.user) if pk is not None else None
    form = CardForm(request.POST if request.method == "POST" else None, instance=card)
    if request.method == "POST" and form.is_valid():
        saved_card = form.save(commit=False)
        saved_card.owner = request.user
        saved_card.save()
        messages.success(request, "Card updated." if card else "Card added.")
        return redirect("wallet:dashboard")
    return render(request, "wallet/card_form.html", {"form": form, "editing": card is not None})


@never_cache
@require_http_methods(["GET"])
def transactions(request, pk=None):
    cards = Card.objects.filter(owner=request.user)
    selected_id = pk if pk is not None else request.GET.get("card")
    card = None
    rows = Transaction.objects.filter(statement__card__owner=request.user).select_related("statement__card").order_by("-transaction_date", "-pk")
    if selected_id:
        try:
            selected_id = int(selected_id)
        except (ValueError, TypeError):
            raise Http404("Card not found.") from None
        card = get_object_or_404(cards, pk=selected_id)
        rows = rows.filter(statement__card=card)
    months = list(rows.dates("transaction_date", "month", order="DESC"))
    month = request.GET.get("month", "")
    dates = {}
    for key in ["start_date", "end_date"]:
        value = request.GET.get(key, "")
        try:
            if value and not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
                raise ValueError()
            dates[key] = date.fromisoformat(value) if value else None
        except ValueError:
            return HttpResponseBadRequest("Choose valid start and end dates in YYYY-MM-DD format.")
    start_date, end_date = dates["start_date"], dates["end_date"]
    if start_date and end_date and start_date > end_date:
        return HttpResponseBadRequest("The end date must be on or after the start date.")
    if start_date or end_date:
        month = ""  # A custom range replaces the month shortcut.
        if start_date:
            rows = rows.filter(transaction_date__gte=start_date)
        if end_date:
            rows = rows.filter(transaction_date__lte=end_date)
    month_date = None
    if month:
        try:
            if not re.fullmatch(r"\d{4}-\d{2}", month):
                raise ValueError()
            month_date = date.fromisoformat(month + "-01")
        except ValueError:
            return HttpResponseBadRequest("Choose a valid month in YYYY-MM format.")
        rows = rows.filter(transaction_date__year=month_date.year, transaction_date__month=month_date.month)
    overrides = dict(MerchantCategoryRule.objects.filter(owner=request.user).values_list("merchant_key", "category"))
    summary = spending_summary(rows.values("transaction_date", "description", "kind", "amount").iterator(), month_date, overrides, start_date=start_date, end_date=end_date)
    page = Paginator(rows, 50).get_page(request.GET.get("page"))
    for row in page:
        row.category_label = resolved_category(row.description, row.kind, overrides)
        row.auto_category = spending_category(row.description, row.kind)
        row.category_override = overrides.get(merchant_key(row.description), "")
        row.merchant_name = merchant_name(row.description)
    return render(request, "wallet/transactions.html", {
        "cards": cards, "card": card, "page": page, "months": months,
        "selected_month": month, "month_date": month_date, "spending": summary,
        "category_choices": CATEGORY_CHOICES,
        "start_date": start_date, "end_date": end_date,
        "filter_query": urlencode({"card": card.pk if card else "", "month": month,
                                   "start_date": start_date.isoformat() if start_date else "",
                                   "end_date": end_date.isoformat() if end_date else ""}),
    })


@never_cache
@require_POST
def transaction_category(request, pk):
    row = get_object_or_404(Transaction, pk=pk, statement__card__owner=request.user)
    category = request.POST.get("category")
    valid_categories = {value for value, _ in CATEGORY_CHOICES}
    if row.kind == "payment" or category is None or (category and category not in valid_categories):
        return JsonResponse({"error": "Choose a valid spending category. Card payments remain excluded from spending."}, status=400)
    key = merchant_key(row.description)
    if category:
        MerchantCategoryRule.objects.update_or_create(
            owner=request.user, merchant_key=key,
            defaults={"merchant_name": merchant_name(row.description)[:300], "category": category},
        )
    else:
        MerchantCategoryRule.objects.filter(owner=request.user, merchant_key=key).delete()
    if request.headers.get("Accept") == "application/json":
        return JsonResponse({"saved": True})
    messages.success(request, "Merchant category remembered." if category else "Automatic merchant category restored.")
    target = request.POST.get("return_to", "")
    if target and url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return redirect(target)
    return redirect("wallet:transactions")
