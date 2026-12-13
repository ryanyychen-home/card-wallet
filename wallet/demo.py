"""Fixed, fictional public demo. Never reads a financial model or saved wallet."""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from .benefit_catalog import profile_for
from .benefit_comparison import compare_categories


@dataclass(frozen=True)
class DemoCard:
    pk: int
    issuer: str
    name: str
    last_four: str
    credit_limit: Decimal
    annual_fee: Decimal
    network: str = "visa"
    choice_category: str = "online_shopping"

    @property
    def bank_logo(self):
        return f"brands/{self.issuer}." + ("ico" if self.issuer == "capital_one" else "svg")

    @property
    def network_logo(self):
        return "brands/visa.svg"

    def get_issuer_display(self):
        return {"bofa":"Bank of America", "chase":"Chase", "capital_one":"Capital One"}[self.issuer]

    def get_network_display(self):
        return "Visa"


def preview_context(params):
    cards = [
        DemoCard(1,"chase","Freedom Unlimited","1111",Decimal("4500"),Decimal("0")),
        DemoCard(2,"chase","Sapphire Preferred","2222",Decimal("8000"),Decimal("95")),
        DemoCard(3,"chase","Amazon Prime Visa","3333",Decimal("12000"),Decimal("0")),
        DemoCard(4,"bofa","Customized Cash Rewards","4444",Decimal("3000"),Decimal("0")),
        DemoCard(5,"capital_one","Venture X","5555",Decimal("18000"),Decimal("395")),
    ]
    sample = [
        ("2026-12-08",1,"Harbor Cafe","Dining","22.40","purchase"),
        ("2026-12-07",4,"Pine Street Market","Groceries & household","72.35","purchase"),
        ("2026-12-06",2,"Northline Rail","Transport","15.00","purchase"),
        ("2026-12-05",3,"Bluebird Books","Shopping","34.90","purchase"),
        ("2026-12-04",5,"Seabreeze Hotel","Travel","180.00","purchase"),
        ("2026-12-03",2,"Monthly Stream","Digital & subscriptions","8.99","purchase"),
        ("2026-12-02",3,"Bluebird Books refund","Shopping","-10.00","credit"),
        ("2026-12-01",1,"Card payment","Card payment","-200.00","payment"),
        ("2026-11-20",1,"Harbor Cafe","Dining","18.60","purchase"),
        ("2026-11-15",4,"Pine Street Market","Groceries & household","64.20","purchase"),
        ("2026-11-10",5,"Demo Air","Travel","240.00","purchase"),
        ("2026-11-04",2,"Monthly Stream","Digital & subscriptions","8.99","purchase"),
    ]
    rows = [dict(day=date.fromisoformat(day), card=cards[card-1], description=name, category=category, amount=Decimal(amount), kind=kind) for day,card,name,category,amount,kind in sample]
    selected_card = next((card for card in cards if str(card.pk)==params.get("card")),None)
    if selected_card:
        rows = [row for row in rows if row["card"] == selected_card]
    start = end = None
    try:
        start = date.fromisoformat(params["start_date"]) if params.get("start_date") else None
        end = date.fromisoformat(params["end_date"]) if params.get("end_date") else None
    except ValueError:
        pass  # A malformed public demo filter never touches real records.
    month = params.get("month", "") if not start and not end else ""
    rows = [row for row in rows if (not start or row["day"]>=start) and (not end or row["day"]<=end) and (not month or row["day"].strftime("%Y-%m")==month)]
    rates = []
    for card in cards:
        profile = profile_for(card)
        rates.extend(dict(category=category,rate=rate,detail=detail,card=card,source=profile["source"]) for category,rate,detail in profile["rates"])
    credits = [
        dict(card=cards[4],name="Capital One Travel credit",allowance="300.00",used="0.00",remaining="300.00",status="Unused",renewal="Jan 15, 2027",kind="Portal credit"),
        dict(card=cards[1],name="Chase Travel hotel credit",allowance="100.00",used="40.00",remaining="60.00",status="Partly used",renewal="May 10, 2027",kind="Statement credit"),
        dict(card=cards[4],name="Global Entry / TSA PreCheck",allowance="120.00",used="120.00",remaining="0.00",status="Fully used",renewal="Jun 1, 2030",kind="Statement credit"),
        dict(card=cards[1],name="DoorDash non-restaurant promo",allowance="10.00",used="0.00",remaining="10.00",status="Unused",renewal="Jan 1, 2027",kind="Partner discount"),
    ]
    statements=[dict(card=card,start=date(2026,month,1),end=date(2026,month,28),count=8+card.pk) for month in [11,10] for card in cards]
    if selected_card:
        statements=[s for s in statements if s["card"]==selected_card]
    tab=params.get("tab","wallet")
    if tab not in {"wallet","transactions","benefits","statements","upload","review"}:
        tab="wallet"
    return dict(preview_mode=True,demo_tab=tab,demo_cards=cards,demo_rows=rows,demo_card=selected_card,
                demo_total_limit=sum(card.credit_limit for card in cards), demo_fees=sum(card.annual_fee for card in cards),
                demo_spending=sum((row["amount"] for row in rows if row["kind"]!="payment"),Decimal(0)),
                demo_credits=credits,demo_statements=statements,
                category_comparisons=compare_categories(rates,Decimal(1),Decimal(1)),
                category_search=params.get("category","")[:100],demo_start=start,demo_end=end,demo_month=month)
