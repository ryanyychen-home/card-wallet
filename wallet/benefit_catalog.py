"""Public issuer terms, reviewed 2026-12-12. No personal benefit balances."""
import re
from datetime import date
from .choice_categories import CUSTOMIZED_CASH_CHOICES, CHOICE_COMPARISON_CATEGORIES, is_customized_cash

REVIEWED_ON = date(2026, 12, 12)
CSP = "https://creditcards.chase.com/rewards-credit-cards/sapphire/preferred"
CFU = "https://www.chase.com/personal/credit-cards/freedom/unlimited"
AMAZON = "https://creditcards.chase.com/cash-back-credit-cards/amazon-prime-rewards"
BOFA = "https://www.bankofamerica.com/credit-cards/products/cash-back-credit-card/cash-back-category-choices/"
VX = "https://www.capitalone.com/credit-cards/venture-x/"
VX_CREDIT = "https://www.capitalone.com/credit-cards/travel-and-miles/"
VX_ENTRY = "https://www.capitalone.com/help-center/credit-cards/tsa-precheck-global-entry-benefits/"


def credit(key, name, amount, kind, frequency, details, source):
    return dict(key=key, name=name, amount=amount, kind=kind, frequency=frequency, details=details, source=source)


PROFILES = [
    ("chase", r"sapphire\s+preferred", dict(source=CSP, rates=[
        ("Chase Travel", "5x points", "Eligible portal bookings; credited hotel purchases excluded."),
        ("Dining", "3x points", "Eligible restaurant purchases."),
        ("Online groceries", "3x points", "Exclusions apply."),
        ("Streaming", "3x points", "Select services."),
        ("Gas stations", "3x points", "Eligible gas purchases."),
        ("EV charging", "3x points", "Eligible charging purchases."),
        ("Vacation homes", "3x points", "Select top brands only; see issuer terms."),
        ("Other travel", "2x points", "Eligible travel outside the portal."),
        ("Other purchases", "1x points", "Base earning rate."),
    ], credits=[
        credit("csp-hotel", "Chase Travel hotel credit", "100.00", "Statement credit", "Account anniversary year", "Hotel bookings through Chase Travel. Reset follows issuer anniversary billing cycles; verify your account's allowance and dates.", CSP),
        credit("csp-entry", "Global Entry / TSA PreCheck / NEXUS", "120.00", "Statement credit", "Once every four years", "Eligible application fee charged to the card. One shared reimbursement benefit.", CSP),
        credit("csp-doordash", "DoorDash non-restaurant promo", "10.00", "Partner discount", "Monthly", "Activated DashPass required. One eligible non-restaurant order per month; unused value is forfeited, so record the full allowance as used after redemption. Ends Dec 31, 2029.", CSP),
    ], promos=[
        ("Lyft", "5x points", "Eligible rides and services through Sep 30, 2027.", date(2027, 9, 30)),
        ("Peloton equipment", "5x points", "Eligible direct purchases over $150; $5,000 purchase cap through Dec 31, 2027.", date(2027, 12, 31)),
    ], note="Published benefits may differ from older account terms. Apple TV: one complimentary year when activated by Dec 31, 2026. Verify eligibility and allowance.")),
    ("chase", r"freedom\s+unlimited", dict(source=CFU, rates=[
        ("Chase Travel", "5% cash back", "Travel booked through Chase Travel."),
        ("Dining", "3% cash back", "Includes eligible takeout and delivery."),
        ("Drugstores", "3% cash back", "Eligible drugstore purchases."),
        ("Other purchases", "1.5% cash back", "Base earning rate."),
    ], credits=[], note="No recurring fixed-dollar credit is included in this catalog. Targeted offers and enrollment promotions may vary.")),
    ("chase", r"amazon|prime\s+visa", dict(source=AMAZON, rates=[
        ("Amazon, Prime Video & Whole Foods", "Up to 5% cash back", "5% requires eligible Prime membership; membership status is not verified here."),
        ("Chase Travel", "Up to 5% cash back", "Eligible Prime membership required for 5%."),
        ("Dining", "2% cash back", "Restaurants."),
        ("Gas stations", "2% cash back", "Eligible gas purchases."),
        ("Local transit", "2% cash back", "Includes eligible commuting and rideshare."),
        ("Other purchases", "1% cash back", "Base earning rate."),
    ], credits=[], note="Rotating Prime Card Bonus offers can earn 10% or more on selected items; eligibility and offers vary. No fixed recurring credit is included.")),
    ("bofa", r"customized\s+cash", dict(source=BOFA, rates=[
        ("Your selected choice category", "3% cash back", "Choose gas/EV, online shopping, dining, travel, drugstores, or home improvement/furnishings. Selection is not known here."),
        ("Groceries & wholesale clubs", "2% cash back", "Shares the $2,500 quarterly purchase cap with the choice category; then 1%."),
        ("Other purchases", "1% cash back", "Base rates shown; relationship bonuses and new-account promotions are not assumed."),
    ], credits=[], note="The 3% and 2% rates share a $2,500 combined quarterly purchase cap. No fixed recurring credit is included in this catalog.")),
    ("capital_one", r"venture\s*x\b", dict(source=VX, rates=[
        ("Capital One Travel hotels & rental cars", "10x miles", "Eligible portal bookings."),
        ("Capital One Travel flights & vacation rentals", "5x miles", "Eligible portal bookings."),
        ("Capital One Entertainment", "5x miles", "Eligible ticket purchases."),
        ("Other purchases", "2x miles", "Base earning rate."),
    ], credits=[
        credit("vx-travel", "Capital One Travel credit", "300.00", "Portal credit", "Account anniversary year", "Applied at portal checkout, not on your statement. Expires before the next anniversary; credited spend earns no miles.", VX_CREDIT),
        credit("vx-entry", "Global Entry / TSA PreCheck", "120.00", "Statement credit", "Once every four years", "One reimbursement for the first eligible application fee charged to the card.", VX_ENTRY),
    ], note="10,000 anniversary miles after the first anniversary. Miles are separate from cash credits.", note_source=VX_CREDIT)),
]


def profile_for(card):
    profile = next((profile for issuer, pattern, profile in PROFILES if card.issuer == issuer and re.search(pattern, card.name, re.I)), None)
    if profile and is_customized_cash(card):
        profile = {**profile, "rates": [row for row in profile["rates"] if row[0] != "Your selected choice category"]}
        selected = getattr(card, "choice_category", "")
        label = dict(CUSTOMIZED_CASH_CHOICES).get(selected)
        if label:
            detail = f"Selected category: {label}. Shares the $2,500 quarterly purchase cap with grocery stores and wholesale clubs; then 1%."
            profile["rates"] += [(category, "3% cash back", detail) for category in CHOICE_COMPARISON_CATEGORIES[selected]]
        else:
            profile["note"] += " Select your current choice category to include its 3% rate in comparisons."
    return profile
