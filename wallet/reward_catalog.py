"""Current public US earning terms, reviewed 2026-12-12; no account data."""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from .branding import ISSUER_LOGOS, NETWORK_NAMES, network_logo

REVIEWED_ON = date(2026, 12, 12)


@dataclass(frozen=True)
class Rule:
    label: str
    rate: Decimal
    tags: frozenset
    requires: frozenset = frozenset()
    cap: Decimal | None = None
    period: str = "year"
    pool: str = ""


def rule(label, rate, tags, *, requires=(), cap=None, period="year", pool=""):
    return Rule(label, Decimal(str(rate)), frozenset(tags.split()), frozenset(requires), Decimal(str(cap)) if cap else None, period, pool)


@dataclass(frozen=True)
class RewardCard:
    slug: str
    issuer: str
    name: str
    annual_fee: Decimal
    base: Decimal
    currency: str
    source: str
    rules: tuple = ()
    note: str = ""

    @property
    def cash(self):
        return self.currency == "Cash back"

    @property
    def bank_logo(self):
        return ISSUER_LOGOS[self.issuer]

    def get_issuer_display(self):
        return self.issuer

    @property
    def network(self):
        if self.slug == "capital-one-venture-x":
            return "visa"
        return {"Chase": "visa", "American Express": "amex", "Citi": "mastercard", "Apple": "mastercard", "Bilt": "mastercard", "Wells Fargo": "visa"}.get(self.issuer, "")

    @property
    def network_logo(self):
        return network_logo(self.network)

    def get_network_display(self):
        return NETWORK_NAMES.get(self.network, "")

    @property
    def network_variants(self):
        # Catalog products describe a family; saved cards retain their actual network.
        networks = ("visa", "mastercard") if self.issuer == "Bank of America" else ("mastercard", "discover") if self.slug == "capital-one-savor" else ("visa", "mastercard", "discover") if self.slug == "capital-one-venture" else ()
        return [(network_logo(value), NETWORK_NAMES[value]) for value in networks]


def card(slug, issuer, name, fee, base, currency, source, rules=(), note=""):
    return RewardCard(slug, issuer, name, Decimal(str(fee)), Decimal(str(base)), currency, source, tuple(rules), note)


CHASE = "https://creditcards.chase.com/"
C1 = "https://www.capitalone.com/credit-cards/"
AMEX = "https://www.americanexpress.com/us/credit-cards/card/"
BOFA = "https://www.bankofamerica.com/credit-cards/products/"
CITI = "https://www.citi.com/credit-cards/"
BILT = "https://www.bilt.com/card/"
WF = "https://creditcards.wellsfargo.com/"

CARDS = (
    card("chase-freedom-unlimited", "Chase", "Freedom Unlimited", 0, "1.5", "Cash back", "https://www.chase.com/personal/credit-cards/freedom/unlimited", [
        rule("Dining & drugstores", 3, "dining drugstores"), rule("Chase Travel", 5, "portal_chase"),
    ]),
    card("chase-sapphire-preferred", "Chase", "Sapphire Preferred", 95, 1, "Chase points", CHASE+"rewards-credit-cards/sapphire/preferred", [
        rule("Chase Travel", 5, "portal_chase"), rule("Dining, gas, EV, streaming & online groceries", 3, "dining gas ev streaming online_groceries"),
        rule("Travel & transit", 2, "travel flights hotels vacation_rentals car_rentals transit"),
    ], "Current ongoing rates; anniversary bonus, targeted offers and temporary partner promotions excluded. Vacation-home top-brand eligibility is not inferred."),
    card("chase-sapphire-reserve", "Chase", "Sapphire Reserve", 795, 1, "Chase points", CHASE+"rewards-credit-cards/sapphire/reserve", [
        rule("Chase Travel", 8, "portal_chase"), rule("Direct flights & hotels", 4, "flights hotels", requires=("direct",)), rule("Dining", 3, "dining"),
    ], "Uses current rates. Direct airline/hotel bookings must be identifiable. Travel credits and rewards exclusions on credited purchases are not modeled."),
    card("chase-prime-visa", "Chase", "Prime Visa", 0, 1, "Cash back", CHASE+"cash-back-credit-cards/amazon-prime-rewards", [
        rule("Dining, gas & local transit", 2, "dining gas transit"),
    ], "Amazon/Whole Foods/Prime Video and Chase Travel earn 5% with eligible Prime membership, otherwise 3%. Prime membership cost is excluded."),
    card("capital-one-venture-x", "Capital One", "Venture X", 395, 2, "Capital One miles", C1+"venture-x/", [
        rule("Portal hotels & rental cars", 10, "hotels car_rentals", requires=("portal_capital_one",)),
        rule("Portal flights & vacation rentals", 5, "flights vacation_rentals", requires=("portal_capital_one",)),
        rule("Capital One Entertainment", 5, "portal_capital_one_entertainment"),
    ], "Travel credits and anniversary miles excluded. Unidentified portal booking types receive the base rate."),
    card("capital-one-venture", "Capital One", "Venture Rewards", 95, 2, "Capital One miles", C1+"venture/", [
        rule("Portal hotels, vacation rentals & rental cars", 5, "hotels vacation_rentals car_rentals", requires=("portal_capital_one",)),
    ]),
    card("capital-one-savor", "Capital One", "Savor Rewards", 0, 1, "Cash back", C1+"savor/", [
        rule("Dining, groceries, entertainment & streaming", 3, "dining groceries entertainment streaming"),
        rule("Capital One Entertainment", 8, "portal_capital_one_entertainment"),
        rule("Portal hotels, vacation rentals & rental cars", 5, "hotels vacation_rentals car_rentals", requires=("portal_capital_one",)),
    ], "Superstores and wholesale clubs do not receive the supermarket bonus."),
    card("amex-gold", "American Express", "Gold Card", 325, 1, "Membership Rewards points", AMEX+"gold-card/", [
        rule("Restaurants", 4, "dining", cap=50000, pool="dining"), rule("U.S. supermarkets", 4, "groceries online_groceries", cap=25000, pool="groceries"),
        rule("Direct/Amex Travel flights", 3, "flights", requires=("airline_or_amex",)),
        rule("Amex Travel prepaid hotels", 5, "hotels", requires=("portal_amex",)),
        rule("Amex Travel prepaid car rentals", 2, "car_rentals", requires=("portal_amex",)),
    ], "U.S. eligibility is assumed for eligible categories. Restaurant and supermarket caps reset each calendar year; then 1x."),
    card("amex-platinum", "American Express", "Platinum Card", 895, 1, "Membership Rewards points", AMEX+"platinum/", [
        rule("Direct/Amex Travel flights", 5, "flights", requires=("airline_or_amex",), cap=500000, pool="flights"),
        rule("Amex Travel prepaid hotels", 5, "hotels", requires=("portal_amex",)),
    ], "Current ongoing annual fee. Credits and lounge benefits excluded; Amex Travel hotels are assumed prepaid when that scenario is enabled."),
    card("amex-blue-cash-preferred", "American Express", "Blue Cash Preferred", 95, 1, "Cash back", AMEX+"blue-cash-preferred/", [
        rule("U.S. supermarkets", 6, "groceries online_groceries", cap=6000, pool="groceries"), rule("Select U.S. streaming", 6, "streaming"),
        rule("U.S. gas & transit", 3, "gas transit"),
    ], "Ongoing $95 fee modeled; first-year fee waiver excluded. Supermarket bonus capped at $6,000 per calendar year, then 1%."),
    card("amex-blue-cash-everyday", "American Express", "Blue Cash Everyday", 0, 1, "Cash back", AMEX+"blue-cash-everyday/", [
        rule("U.S. supermarkets", 3, "groceries online_groceries", cap=6000, pool="groceries"),
        rule("U.S. gas stations", 3, "gas", cap=6000, pool="gas"), rule("U.S. online retail", 3, "online_shopping", cap=6000, pool="online"),
    ], "Each 3% category has its own $6,000 calendar-year purchase cap, then 1%. Online services are excluded from online retail."),
    card("bofa-customized-cash", "Bank of America", "Customized Cash Rewards", 0, 1, "Cash back", BOFA+"cash-back-credit-card/cash-back-category-choices/", [
        rule("Groceries & wholesale clubs", 2, "groceries online_groceries wholesale", cap=2500, period="quarter", pool="combined"),
    ], "Chosen 3% category shares a $2,500 calendar-quarter purchase cap with 2% groceries/wholesale, then 1%. First-year 6% promotion and relationship bonuses excluded."),
    card("bofa-unlimited-cash", "Bank of America", "Unlimited Cash Rewards", 0, "1.5", "Cash back", BOFA+"unlimited-cash-back-credit-card/"),
    card("citi-double-cash", "Citi", "Double Cash", 0, 2, "Cash back", CITI+"citi-double-cash-credit-card", [
        rule("Citi Travel hotels, rentals & attractions", 5, "hotels car_rentals entertainment", requires=("portal_citi",)),
    ], "Assumes purchases are paid off: 1% when buying plus 1% as paid. Repayment transactions are not counted again."),
    card("citi-strata-premier", "Citi", "Strata Premier", 95, 1, "Citi ThankYou points", CITI+"citi-strata-premier-credit-card", [
        rule("Dining, supermarkets, gas & EV", 3, "dining groceries online_groceries gas ev"), rule("Flights & hotels", 3, "flights hotels"),
        rule("Citi Travel hotels, rentals & attractions", 10, "hotels car_rentals entertainment", requires=("portal_citi",)),
    ]),
    card("apple-card", "Apple", "Apple Card", 0, 1, "Cash back", "https://www.apple.com/apple-card/", [
        rule("Apple purchases", 3, "apple"), rule("Apple Pay", 2, "any", requires=("apple_pay",)),
        rule("Selected Apple Pay partners", 3, "apple_partner", requires=("apple_pay",)),
    ], "Defaults to non-Apple-Pay spending. Enabling Apple Pay assumes all non-Apple purchases support it. Partner eligibility and merchant coding remain estimates; special booking-link offers excluded."),
    card("bilt-blue", "Bilt", "Blue", 0, 1, "Bilt points", BILT+"blue", [
        rule("Bilt Travel hotels", 3, "hotels", requires=("portal_bilt",)), rule("Bilt Travel flights", 2, "flights", requires=("portal_bilt",)),
    ], "Everyday points under housing-only rewards. Housing rewards, Bilt Cash, Rent Day, linked partners and accelerators excluded."),
    card("bilt-obsidian", "Bilt", "Obsidian", 95, 1, "Bilt points", BILT+"obsidian", [
        rule("Bilt Travel hotels", 4, "hotels", requires=("portal_bilt",)), rule("Bilt Travel flights", 3, "flights", requires=("portal_bilt",)),
        rule("Travel & transit", 2, "travel flights hotels vacation_rentals car_rentals transit"),
    ], "Choose dining or grocery for 3x; grocery capped at $25,000/calendar year. Housing rewards, Bilt Cash, Rent Day, linked partners and accelerators excluded."),
    card("bilt-palladium", "Bilt", "Palladium", 495, 2, "Bilt points", BILT+"palladium", [
        rule("Bilt Travel hotels", 4, "hotels", requires=("portal_bilt",)), rule("Bilt Travel flights", 3, "flights", requires=("portal_bilt",)),
    ], "Everyday points under housing-only rewards. Housing rewards, Bilt Cash, Rent Day, linked partners and accelerators excluded."),
    card("wells-active-cash", "Wells Fargo", "Active Cash", 0, 2, "Cash back", WF+"active-cash-credit-card/"),
    card("wells-autograph", "Wells Fargo", "Autograph", 0, 1, "Wells Fargo points", WF+"autograph-visa-credit-card/", [
        rule("Dining, travel, gas/EV, transit, streaming & phone plans", 3, "dining travel flights hotels vacation_rentals car_rentals gas ev transit streaming phone"),
    ], "Phone plans exclude internet/cable-only services; streaming eligibility is estimated from recognizable providers."),
)
CARD_BY_SLUG = {item.slug: item for item in CARDS}
