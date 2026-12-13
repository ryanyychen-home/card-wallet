"""Estimated merchant categories; never count card repayments as spending."""

from collections import defaultdict
from decimal import Decimal
import re
import hashlib
import unicodedata


CATEGORY_RULES = [
    ("Phone & internet", r"\b(?:SPECTRUM|TMOBILE|T-MOBILE|ATT\*|AT&T|VERIZON|COMCAST|XFINITY)"),
    ("Utilities", r"\b(?:DWP|UTILITY|UTILITIES|EDISON|SOCALGAS|PG&E)\b"),
    ("Insurance", r"\b(?:ALLSTATE|INSURANCE|INSURA|GEICO|PROGRESSIVE)\b"),
    ("Digital & subscriptions", r"APPLE\.COM/BILL|STEAMGAMES|STEAMPOWERED|NETFLIX|SPOTIFY|NAME.?CHEAP|GOOGLE\s+(?:PLAY|STORAGE)|ADOBE"),
    ("Education & books", r"BOOKSTORE|TUITION|TEXTBOOK|COURSERA|UDEMY"),
    ("Dining", r"\b(?:MCDONALD|STARBUCKS|CHIPOTLE|CHICK-FIL-A|CAVA|POPEYES|COFFEE|PIZZA|RESTAURANT|YARD HOUSE|TACOS|TST\*)"),
    ("Groceries & household", r"\b(?:RALPHS|COSTCO|WHOLE FOODS|TRADER JOE|ALDI|SAFEWAY|EREWHON|YAMIBUY|YAMI\.COM)"),
    ("Health & pharmacy", r"CVS/PHARMACY|WALGREENS|PHARMACY|HOSPITAL|DENTAL|CLINIC"),
    ("Transport", r"\b(?:LYFT|UBER|WAYMO|PARKING|SHELL|CHEVRON|EXXON|CARWASH|CAR WASH|USPS)\b|WASH KIOSK"),
    ("Travel", r"AIRBNB|AIRLINES|AIRWAYS|CHASE TRAVEL|TRIPCHRG|HOTEL|MARRIOTT|HILTON|USCUSTOMS|TRUSTEDTRAVELER"),
    ("Entertainment & recreation", r"\b(?:AMC|LEGOLAND|ENCHANT|BADMINTON|LANES|TICKET OFFICE|DISNEY|CINEMA)\b"),
    ("Shopping", r"AMAZON|AMZN|NIKE|NORDSTROM|ZARA|WHIRLPOOL|TOMMY|HILFIGER|ADIDAS|SUNGLASS|KATE SPADE|LUSH|NORTH FACE|SHIBUYALA|MAUYA"),
]
COMPILED_RULES = [(name, re.compile(pattern, re.I)) for name, pattern in CATEGORY_RULES]
CATEGORY_CHOICES = [(name, name) for name in sorted({name for name, _ in CATEGORY_RULES} | {"Other", "Card fees", "Interest"})]
MERCHANT_BRANDS = [
    ("UBER EATS", r"^UBER.*EATS|^UBEREATS"),
    ("APPLE.COM/BILL", r"^APPLE\.COM/BILL\b"),
    ("AMAZON", r"^(?:AMAZON|AMZN)\b"),
    ("LYFT", r"^LYFT\b"), ("UBER", r"^UBER\b"),
    ("STARBUCKS", r"^STARBUCKS\b"), ("COSTCO", r"^COSTCO\b"),
    ("CVS PHARMACY", r"^CVS/PHARMACY\b"), ("RALPHS", r"^RALPHS\b"),
    ("SPECTRUM", r"^SPECTRUM\b"), ("T-MOBILE", r"^(?:TMOBILE|T-MOBILE)\b"),
    ("AT&T", r"^(?:ATT\*|AT&T)"),
    ("STEAM", r"^STEAM(?:GAMES|POWERED)\.COM\b"),
]


def merchant_name(description):
    name = " ".join(unicodedata.normalize("NFKC", description).upper().split())
    name = re.sub(r"^(?:TST|SQ|SNACK)\s*\*\s*", "", name)
    for brand, pattern in MERCHANT_BRANDS:
        if re.search(pattern, name):
            return brand
    # Be conservative with unknown merchants: normalize phone formatting and
    # whitespace, retaining names/locations rather than merging on fuzzy matches.
    name = re.sub(r"\b\d{3}[-. ]\d{3}[-. ]?\d{4}\b", " ", name)
    return " ".join(name.split()) or " ".join(description.upper().split())


def merchant_key(description):
    return hashlib.sha256(merchant_name(description).encode("utf-8")).hexdigest()


def resolved_category(description, kind, overrides=None):
    if kind == "payment":
        return "Card payment"
    return (overrides or {}).get(merchant_key(description)) or spending_category(description, kind)


def spending_category(description, kind):
    if kind == "payment":
        return "Card payment"
    if kind == "fee":
        return "Card fees"
    if kind == "interest":
        return "Interest"
    return next((name for name, pattern in COMPILED_RULES if pattern.search(description)), "Other")


def spending_summary(rows, selected_month=None, overrides=None, *, start_date=None, end_date=None):
    categories = defaultdict(lambda: Decimal("0.00"))
    first = last = None
    total = Decimal("0.00")
    for row in rows:
        if row["kind"] == "payment":
            continue
        day = row["transaction_date"]
        first = min(first, day) if first else day
        last = max(last, day) if last else day
        amount = row["amount"]
        total += amount
        categories[resolved_category(row["description"], row["kind"], overrides)] += amount
    months = 0
    period_start, period_end = start_date or first, end_date or last
    if selected_month:
        months = 1
    elif period_start and period_end:
        months = (period_end.year - period_start.year) * 12 + period_end.month - period_start.month + 1
    return {
        "total": total,
        "average": total / months if months else Decimal("0.00"),
        "months": months, "first": first, "last": last,
        "period_start": period_start, "period_end": period_end,
        "categories": [{"name": name, "amount": amount} for name, amount in sorted(categories.items(), key=lambda item: item[1], reverse=True)],
    }
