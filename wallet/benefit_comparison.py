from collections import defaultdict
from decimal import Decimal
import re


def compare_categories(rows, chase_cpp, capital_one_cpp):
    categories = defaultdict(list)
    base = {}
    for row in rows:
        categories[row["category"]].append(row)
        if row["category"] == "Other purchases":
            base[row["card"].pk] = row
    result = []
    for category, specific in sorted(categories.items()):
        by_card = {row["card"].pk: row for row in specific}
        candidates = []
        for pk, fallback in base.items():
            row = dict(by_card.get(pk, fallback))
            cash = "%" in row["rate"]
            numeric = Decimal(re.search(r"\d+(?:\.\d+)?", row["rate"])[0])
            cpp = capital_one_cpp if row["card"].issuer == "capital_one" else chase_cpp
            percentage = numeric if cash else numeric * cpp
            row.update(percentage=percentage, percentage_label=f"{percentage.normalize():f}",
                       estimated=not cash, base_rate=pk not in by_card)
            if row["base_rate"]:
                row["detail"] = "Base rate; no category bonus listed. " + row["detail"]
            candidates.append(row)
        # Keep a single winner; prefer unconditional cash back when values tie.
        candidates.sort(key=lambda row: (-row["percentage"], "Up to" in row["rate"], row["estimated"], row["card"].name, row["card"].pk))
        if candidates:
            result.append({"name": category, "winner": candidates[0], "cards": candidates})
    return result
