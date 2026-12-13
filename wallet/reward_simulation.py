"""Read-only reward estimates. All money and reward arithmetic uses Decimal."""
from collections import defaultdict
from datetime import date
from decimal import Decimal
import calendar
import re

from .reward_catalog import rule
from .spending import resolved_category

ZERO = Decimal(0)
TRAVEL = "travel flights hotels vacation_rentals car_rentals transit"
LABELS = {
    "dining": "Dining", "groceries": "Supermarkets", "wholesale": "Wholesale clubs",
    "superstores": "Superstores", "gas": "Gas stations", "ev": "EV charging",
    "transit": "Transit & rideshare", "flights": "Flights", "hotels": "Hotels",
    "vacation_rentals": "Vacation rentals", "car_rentals": "Rental cars", "travel": "Other travel",
    "drugstores": "Drugstores", "streaming": "Streaming", "phone": "Phone plans",
    "internet": "Internet & cable", "entertainment": "Entertainment",
    "online_shopping": "Online retail", "home_improvement": "Home improvement & furnishings", "other": "Other purchases",
}


def reward_tags(description, category):
    text = description.upper()
    has = lambda pattern: bool(re.search(pattern, text))
    primary = {
        "Dining": "dining", "Groceries & household": "groceries", "Travel": "travel",
        "Entertainment & recreation": "entertainment",
    }.get(category, "other")
    if category == "Groceries & household":
        if has(r"COSTCO.*GAS|SAM.?S.*FUEL"):
            primary = "gas"
        elif has(r"COSTCO|SAM.?S CLUB|BJ.?S WHOLESALE"):
            primary = "wholesale"
        elif has(r"WAL.?MART|TARGET"):
            primary = "superstores"
    elif category == "Transport":
        if has(r"SHELL|CHEVRON|EXXON|MOBIL\b|GAS STATION|FUEL|COSTCO.*GAS"):
            primary = "gas"
        elif has(r"CHARGEPOINT|ELECTRIFY|EVGO|EV CHARGING|TESLA.*(?:SUPERCHARG|CHARG)"):
            primary = "ev"
        elif has(r"UBER|LYFT|WAYMO|PARKING|TOLL|TRANSIT|METRO|RAIL|BUS\b"):
            primary = "transit"
    elif category == "Health & pharmacy" and has(r"CVS|WALGREENS|DUANE READE|RITE ?AID|PHARMACY"):
        primary = "drugstores"
    elif category == "Digital & subscriptions" and has(r"NETFLIX|SPOTIFY|HULU|DISNEY\+|DISNEYPLUS|APPLE.*(?:MUSIC|TV)|YOUTUBE.*(?:PREMIUM|TV)|PARAMOUNT|PEACOCK|MAX\.COM|HBO"):
        primary = "streaming"
    elif category == "Phone & internet":
        primary = "phone" if has(r"T.?MOBILE|VERIZON|AT&T|ATT\*|WIRELESS|MINT MOBILE") else "internet"
    elif category == "Shopping":
        if has(r"HOME ?DEPOT|LOWE.?S|ACE HARDWARE|IKEA|WAYFAIR|FURNITURE"):
            primary = "home_improvement"
        elif has(r"AMAZON|AMZN|ETSY|EBAY|ONLINE|\.COM"):
            primary = "online_shopping"
    if category == "Travel":
        if has(r"AIRLINES|AIRWAYS|DELTA AIR|UNITED AIR|SOUTHWEST|JETBLUE|ALASKA AIR|AIR CANADA"):
            primary = "flights"
        elif has(r"HOTEL|MARRIOTT|HILTON|HYATT|MOTEL|RESORT"):
            primary = "hotels"
        elif has(r"AIRBNB|VRBO"):
            primary = "vacation_rentals"
        elif has(r"HERTZ|AVIS|BUDGET.*RENT|ENTERPRISE.*RENT|CAR RENTAL"):
            primary = "car_rentals"
        elif has(r"USCUSTOMS|TRUSTEDTRAVELER|GLOBAL ENTRY|TSA PRE"):
            primary = "other"
    tags = {"any", primary}
    if primary == "groceries" and has(r"INSTACART|ONLINE|AMAZON.*FRESH"):
        tags.add("online_groceries")
    if has(r"AMAZON|AMZN|PRIME VIDEO"):
        tags.add("amazon")
    if has(r"WHOLE ?FOODS"):
        tags.add("whole_foods")
    if has(r"APPLE\.COM|APPLE STORE|APPLE ONLINE|ITUNES"):
        tags.add("apple")
    if has(r"NIKE\b|UBER|WALGREENS|DUANE READE|EXXON|MOBIL\b|CHARGEPOINT"):
        tags.add("apple_partner")
    for tag, pattern in {
        "portal_chase": r"CHASE\s*TRAVEL|TRIPCHRG",
        "portal_capital_one": r"CAPITAL\s*ONE\s*TRAVEL|CAPITALONETRAVEL",
        "portal_amex": r"AMEX\s*TRAVEL|AMEXTRAVEL|AMERICAN EXPRESS TRAVEL",
        "portal_citi": r"CITI\s*TRAVEL|CITITRAVEL",
        "portal_bilt": r"BILT\s*TRAVEL",
        "portal_capital_one_entertainment": r"CAPITAL\s*ONE\s*ENTERTAINMENT",
    }.items():
        if has(pattern):
            tags.add(tag)
    if primary in {"flights", "hotels"} and not any(tag.startswith("portal_") for tag in tags) and not has(r"EXPEDIA|BOOKING\.COM|AGODA|HOTELS\.COM|PRICELINE"):
        tags.add("direct")
    return primary, tags


def scenario_rules(card, options):
    rules = list(card.rules)
    if card.slug == "chase-prime-visa":
        rules.append(rule("Amazon, Whole Foods, Prime Video & Chase Travel", 5 if options["prime"] == "yes" else 3, "amazon whole_foods portal_chase"))
    if card.slug == "bofa-customized-cash":
        tags = {
            "gas_ev": "gas ev", "online_shopping": "online_shopping streaming internet",
            "dining": "dining", "travel": TRAVEL, "drug_stores": "drugstores", "home_improvement": "home_improvement",
        }[options["bofa_category"]]
        rules.append(rule("Selected BofA 3% category", 3, tags, cap=2500, period="quarter", pool="combined"))
    if card.slug == "bilt-obsidian":
        grocery = options["bilt_category"] == "groceries"
        rules.append(rule("Chosen Bilt 3x category", 3, "groceries online_groceries" if grocery else "dining", cap=25000 if grocery else None, pool="groceries"))
    return rules


def annual_fee_share(fee, start, end):
    if not start or not end:
        return ZERO
    total = ZERO
    for year in range(start.year, end.year + 1):
        first, last = max(start, date(year, 1, 1)), min(end, date(year, 12, 31))
        total += fee * Decimal((last-first).days+1) / Decimal(366 if calendar.isleap(year) else 365)
    return total


def simulate(rows, card, options, start, end, overrides=None):
    rules = scenario_rules(card, options)
    pools = defaultdict(lambda: ZERO)
    categories = defaultdict(lambda: {"spend": ZERO, "units": ZERO, "rates": set(), "count": 0})
    monthly = defaultdict(lambda: {"spend": ZERO, "units": ZERO})
    excluded = defaultdict(lambda: ZERO)
    count = prior_count = 0
    if not start or not end:
        return {"categories": [], "monthly": [], "spend": ZERO, "units": ZERO, "value": ZERO, "fee": ZERO, "net": ZERO, "count": 0, "prior_count": 0, "excluded": []}
    for row in sorted(rows, key=lambda row: (row["transaction_date"], row.get("pk", 0))):
        day, amount = row["transaction_date"], row["amount"]
        if day > end or (day < start and options["cap_history"] == "fresh"):
            continue
        selected = start <= day <= end
        if row["kind"] not in {"purchase", "credit"}:
            if selected:
                excluded[{"payment": "Card repayments", "fee": "Fees", "interest": "Interest"}.get(row["kind"], "Other non-purchases")] += amount
            continue
        if re.search(r"MORTGAGE|RENT PAYMENT|BILT.*RENT|CASH ADVANCE|BALANCE TRANSFER", row["description"], re.I):
            if selected:
                excluded["Housing / cash-equivalent transactions"] += amount
            continue
        category = resolved_category(row["description"], row["kind"], overrides)
        primary, tags = reward_tags(row["description"], category)
        if options["apple_pay"] == "all":
            tags.add("apple_pay")
        if options["portal"] == "eligible" and tags & {"flights", "hotels", "vacation_rentals", "car_rentals"}:
            issuer_portal = {"Chase": "chase", "Capital One": "capital_one", "American Express": "amex", "Citi": "citi", "Bilt": "bilt"}.get(card.issuer)
            if issuer_portal:
                tags.add("portal_"+issuer_portal)
                tags.discard("direct")
        if "direct" in tags or "portal_amex" in tags:
            tags.add("airline_or_amex")
        matching = [item for item in rules if item.tags & tags and item.requires <= tags and item.rate > card.base]
        best = max(matching, key=lambda item: item.rate, default=None)
        rate = best.rate if best else card.base
        bonus_spend = amount
        if best and best.cap:
            period = (day.year, (day.month-1)//3) if best.period == "quarter" else (day.year,)
            key = (best.pool or best.label, period)
            used = pools[key]
            # Reward only the change in net spending below the cap. A refund
            # first unwinds above-cap spending before restoring bonus headroom.
            updated = used+amount
            bonus_spend = min(best.cap, max(ZERO, updated))-min(best.cap, max(ZERO, used))
            pools[key] = updated
        units = bonus_spend*rate + (amount-bonus_spend)*card.base
        if not selected:
            prior_count += 1
            continue
        count += 1
        group = categories[LABELS[primary]]
        group["count"] += 1
        group["spend"] += amount
        group["units"] += units
        suffix = '%' if card.cash else 'x'
        rate_label = f"{rate.normalize():f}{suffix}"
        if best and best.cap and bonus_spend != amount:
            base_label = f"{card.base.normalize():f}{suffix}"
            rate_label = f"{rate_label} / {base_label} (cap applied)" if bonus_spend else f"{base_label} (cap reached)"
        group["rates"].add(rate_label)
        month = monthly[day.replace(day=1)]
        month["spend"] += amount
        month["units"] += units
    factor = (Decimal(1) if card.cash else options["cpp"])/100
    spend = sum((item["spend"] for item in categories.values()), ZERO)
    units = sum((item["units"] for item in categories.values()), ZERO)
    fee = annual_fee_share(card.annual_fee, start, end)
    return {
        "categories": [{"name": name, **values, "value": values["units"]*factor, "rates": ", ".join(sorted(values["rates"]))} for name, values in sorted(categories.items())],
        "monthly": [{"month": month, **values, "value": values["units"]*factor} for month, values in sorted(monthly.items())],
        "spend": spend, "units": units, "value": units*factor, "fee": fee, "net": units*factor-fee,
        "count": count, "prior_count": prior_count,
        "excluded": [{"name": name, "amount": value} for name, value in sorted(excluded.items())],
    }
