import re


CUSTOMIZED_CASH_CHOICES = [
    ("gas_ev", "Gas & EV Charging Stations"),
    ("online_shopping", "Online Shopping"),
    ("dining", "Dining"),
    ("travel", "Travel"),
    ("drug_stores", "Drug Stores"),
    ("home_improvement", "Home Improvement & Furnishings"),
]

# Match existing comparison categories so the chosen bonus competes correctly.
CHOICE_COMPARISON_CATEGORIES = {
    "gas_ev": ("Gas stations", "EV charging"),
    "online_shopping": ("Online shopping",),
    "dining": ("Dining",), "travel": ("Other travel", "Local transit", "Vacation homes"),
    "drug_stores": ("Drugstores",),
    "home_improvement": ("Home improvement & furnishings",),
}


def is_customized_cash(card):
    return card.issuer == "bofa" and bool(re.search(r"customized\s+cash", card.name, re.I))
