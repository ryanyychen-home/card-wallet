"""Deliberately varied fictional household; never reads a financial model."""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from .benefit_comparison import compare_categories
from .branding import ISSUER_LOGOS, NETWORK_NAMES, network_logo


@dataclass(frozen=True)
class DemoCard:
    pk: int
    issuer: str
    name: str
    last_four: str
    credit_limit: Decimal | None
    annual_fee: Decimal
    network: str = ""
    next_statement_closing_on: date | None = None

    @property
    def bank_logo(self):
        return ISSUER_LOGOS[self.get_issuer_display()]

    @property
    def network_logo(self):
        return network_logo(self.network)

    def get_issuer_display(self):
        return {"amex": "American Express", "citi": "Citi", "discover": "Discover", "capital_one": "Capital One"}[self.issuer]

    def get_network_display(self):
        return NETWORK_NAMES.get(self.network, "")


def sample_cards():
    return [
        DemoCard(1, "amex", "Gold Card", "8126", None, Decimal("325"), "amex", date(2025, 6, 9)),
        DemoCard(2, "citi", "Double Cash", "4307", Decimal("9200"), Decimal("0"), "mastercard", date(2025, 6, 17)),
        DemoCard(3, "discover", "Discover it Cash Back", "9582", Decimal("1800"), Decimal("0"), "discover", date(2025, 6, 22)),
        DemoCard(4, "capital_one", "Savor Rewards", "6205", Decimal("6700"), Decimal("0"), "mastercard", date(2025, 6, 3)),
    ]


def sample_transactions():
    sample = [
        ("2025-05-28", 1, "Juniper Kitchen", "Dining", "86.75", "purchase"),
        ("2025-05-26", 4, "Maple Grove Market", "Groceries & household", "134.20", "purchase"),
        ("2025-05-24", 2, "City Rail Pass", "Transport", "48.00", "purchase"),
        ("2025-05-21", 3, "Cedar Garden Center", "Shopping", "62.15", "purchase"),
        ("2025-05-19", 2, "Lakeside Hotel", "Travel", "327.80", "purchase"),
        ("2025-05-16", 4, "Starlight Cinema", "Entertainment & recreation", "29.00", "purchase"),
        ("2025-05-13", 3, "Cedar Garden Center refund", "Shopping", "-18.50", "credit"),
        ("2025-05-10", 1, "Thank you - payment", "Card payment", "-425.00", "payment"),
        ("2025-05-08", 4, "Netflix", "Digital & subscriptions", "17.99", "purchase"),
        ("2025-05-03", 1, "Elm Street Bakery", "Dining", "12.80", "purchase"),
        ("2025-04-27", 4, "Maple Grove Market", "Groceries & household", "92.60", "purchase"),
        ("2025-04-22", 2, "Neighborhood Dental", "Health & pharmacy", "115.00", "purchase"),
        ("2025-04-17", 1, "Juniper Kitchen", "Dining", "54.30", "purchase"),
        ("2025-04-08", 4, "Netflix", "Digital & subscriptions", "17.99", "purchase"),
        ("2025-03-25", 2, "City Rail Pass", "Transport", "48.00", "purchase"),
        ("2025-03-18", 3, "Ceramics Workshop", "Entertainment & recreation", "75.00", "purchase"),
        ("2025-03-11", 4, "Maple Grove Market", "Groceries & household", "78.45", "purchase"),
        ("2025-03-08", 4, "Netflix", "Digital & subscriptions", "17.99", "purchase"),
    ]
    return [dict(pk=index, transaction_date=date.fromisoformat(day), card_pk=card, description=name, category=category, amount=Decimal(amount), kind=kind) for index, (day, card, name, category, amount, kind) in enumerate(sample, 1)]


def preview_context(params):
    cards = sample_cards()
    rows = [{**row, "day": row["transaction_date"], "card": cards[row["card_pk"]-1]} for row in sample_transactions()]
    selected_card = next((card for card in cards if str(card.pk) == params.get("card")), None)
    if selected_card:
        rows = [row for row in rows if row["card"] == selected_card]
    start = end = None
    try:
        start = date.fromisoformat(params["start_date"]) if params.get("start_date") else None
        end = date.fromisoformat(params["end_date"]) if params.get("end_date") else None
    except ValueError:
        pass
    month = params.get("month", "") if not start and not end else ""
    rows = [row for row in rows if (not start or row["day"] >= start) and (not end or row["day"] <= end) and (not month or row["day"].strftime("%Y-%m") == month)]
    # Only public product terms and fictional usage below; no owner portfolio.
    sources = ["https://www.americanexpress.com/us/credit-cards/card/gold-card/", "https://www.citi.com/credit-cards/citi-double-cash-credit-card", "https://www.discover.com/credit-cards/cash-back/it-card/", "https://www.capitalone.com/credit-cards/savor/"]
    sample_rates = [
        [("Other purchases", "1x points", "Base rate."), ("Dining", "4x points", "Restaurant cap $50,000/year, then 1x."), ("Supermarkets", "4x points", "U.S. supermarket cap $25,000/year, then 1x.")],
        [("Other purchases", "2% cash back", "1% when buying plus 1% when paying; assumes purchases paid off.")],
        [("Other purchases", "1% cash back", "Rotating activated bonuses are not modeled in this example.")],
        [("Other purchases", "1% cash back", "Base rate."), ("Dining", "3% cash back", "Eligible restaurants."), ("Supermarkets", "3% cash back", "Excludes superstores and wholesale clubs."), ("Entertainment", "3% cash back", "Eligible entertainment."), ("Streaming", "3% cash back", "Select services.")],
    ]
    rates = [dict(category=category, rate=rate, detail=detail, card=card, source=sources[index]) for index, card in enumerate(cards) for category, rate, detail in sample_rates[index]]
    credits = [
        dict(card=cards[0], name="Monthly dining credit", allowance="10.00", used="0.00", remaining="10.00", status="Unused", renewal="Jun 1, 2025", kind="Statement credit · Enrollment required"),
        dict(card=cards[0], name="Monthly Uber Cash", allowance="10.00", used="6.25", remaining="3.75", status="Partly used", renewal="Jun 1, 2025", kind="Partner benefit · Example balance"),
        dict(card=cards[0], name="Resy dining credit", allowance="50.00", used="50.00", remaining="0.00", status="Fully used", renewal="Jul 1, 2025", kind="Semiannual statement credit · Enrollment required"),
    ]
    statements = [dict(card=card, start=date(2025, month, 1), end=date(2025, month, 28), count=5+card.pk) for month in [4, 3] for card in cards]
    if selected_card:
        statements = [statement for statement in statements if statement["card"] == selected_card]
    tab = params.get("tab", "wallet")
    if tab not in {"wallet", "transactions", "benefits", "statements", "upload", "review"}:
        tab = "wallet"
    return dict(preview_mode=True, demo_tab=tab, demo_cards=cards, demo_rows=rows, demo_card=selected_card,
                demo_total_limit=sum(card.credit_limit or Decimal(0) for card in cards), demo_fees=sum(card.annual_fee for card in cards),
                demo_spending=sum((row["amount"] for row in rows if row["kind"] != "payment"), Decimal(0)),
                demo_credits=credits, demo_statements=statements,
                category_comparisons=compare_categories(rates, Decimal(1), Decimal(1)),
                category_search=params.get("category", "")[:100], demo_start=start, demo_end=end, demo_month=month,
                demo_review_rows=[row for row in sample_transactions() if row["card_pk"] == 4 and row["transaction_date"].month == 5])
