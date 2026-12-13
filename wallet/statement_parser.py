"""Conservative, local text parsers for US consumer credit-card statements.

Amounts are signed debt changes: purchases/fees positive, payments/refunds negative.
No current-year guesses and no network or AI services are used.
"""

import calendar
from datetime import date, timedelta
from decimal import Decimal
import re

PARSER_VERSION = "consumer-v9"
MAX_ROWS = 500
MONTH = r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
ISO_DATE = r"\d{4}-\d{2}-\d{2}"
NUM_DATE = r"\d{1,2}/\d{1,2}(?:/(?:\d{4}|\d{2}))?"
WORD_DATE = rf"{MONTH}\.?\s+\d{{1,2}}(?:,?\s+\d{{4}})?"
DATE = rf"(?:{ISO_DATE}|{NUM_DATE}|{WORD_DATE})"
FULL_DATE = rf"(?:{ISO_DATE}|\d{{1,2}}/\d{{1,2}}/(?:\d{{4}}|\d{{2}})|{MONTH}\.?\s+\d{{1,2}},?\s+\d{{4}})"
PERIOD = rf"(?P<start>{DATE})\s*(?:-|–|—|through|to)\s*(?P<end>{FULL_DATE})\b"
MONEY = r"(?:-\s*\$?\s*|\$\s*-?\s*|\()?(?:\d[\d,]*)?\.\d{2}\)?(?:\s*(?:CR|-))?"
ROW_START = re.compile(rf"^\s*(?P<date>{DATE})\s+(?:(?P<posted>{DATE})\s+)?(?P<body>.+)$", re.I)
ROW_AMOUNT = re.compile(rf"^(?P<description>.+?)\s+(?P<amount>{MONEY})\s*$", re.I)
ISSUERS = {"bofa": r"\bbank\s*of\s*america\b", "chase": r"\b(?:chase|jpmorgan)\b", "capital_one": r"\bcapital\s*one\b"}
BANK_PAYMENT = re.compile(
    r"^(?:payment\s+(?:[-–]\s*)?(?:thank\s+you|received|from)|online\s+(?:payment|pymt|pmt)|"
    r"online/mobile\s+payment|"
    r"(?:automatic|autopay|auto\s+pay|mobile|electronic)\s+(?:card\s+)?payment|"
    r"capital\s+one\s+(?:online|mobile|auto\s*pay)\s+(?:payment|pymt|pmt)|e-?payment\s+received)\b",
    re.I,
)


class StatementParseError(ValueError):
    pass


CARD_PRODUCTS = {
    "sapphire_preferred": r"sapphire\s+preferred",
    "sapphire_reserve": r"sapphire\s+reserve",
    "freedom_unlimited": r"freedom\s+unlimited",
    "freedom_flex": r"freedom\s+flex",
    "amazon_prime": r"(?:amazon\s+prime|prime\s+visa|amazon\s+visa)",
    "customized_cash": r"customized\s+cash",
    "venture_x": r"venture\s*x\b",
}


def extract_card_identity(text):
    # Only account-labeled values, never arbitrary transaction/reference digits.
    numbers = re.findall(
        r"\b(?:account\s*(?:number|no\.?|#)|(?:account|card)\s+ending\s+(?:in\s+)?)"
        r"\s*:?\s*(?:[Xx*•\d][ -]?){0,24}?(\d{4})(?![\d -]*\d)",
        text, re.I,
    )
    return {
        "last_fours": sorted(set(numbers)),
        "products": [name for name, pattern in CARD_PRODUCTS.items() if re.search(pattern, text, re.I)],
    }


def card_identity_warnings(extracted, card):
    identity = extracted.get("card_identity", {})
    warnings = []
    numbers = identity.get("last_fours", [])
    if card.last_four and numbers and card.last_four not in numbers:
        warnings.append(f"Statement account ends in {', '.join(numbers)}; selected card ends in {card.last_four}. This may be a different or replaced card.")
    selected = {key for key, pattern in CARD_PRODUCTS.items() if re.search(pattern, card.name, re.I)}
    detected = set(identity.get("products", []))
    if selected and detected and not selected.intersection(detected):
        names = ", ".join(name.replace("_", " ").title() for name in sorted(detected))
        warnings.append(f"Statement mentions {names}, which differs from the selected card product. Check that you selected the correct card.")
    return warnings


def money(value):
    negative = "-" in value or "(" in value or "CR" in value.upper()
    result = Decimal(re.sub(r"[^\d.]", "", value))
    if result > Decimal("9999999999.99"):
        raise StatementParseError("An amount exceeds the supported range. Check this statement manually.")
    return -result if negative else result


def parse_date(value, anchor=None):
    value = value.strip().replace(",", "").replace(".", "")
    if re.fullmatch(ISO_DATE, value):
        return date.fromisoformat(value)
    if "/" in value:
        parts = [int(part) for part in value.split("/")]
        month, day = parts[:2]
        year = parts[2] if len(parts) == 3 else None
        if year is not None and year < 100:
            year += 2000
    else:
        parts = value.split()
        month = next((i for i in range(1, 13) if calendar.month_name[i].lower().startswith(parts[0].lower()[:3])), 0)
        day = int(parts[1])
        year = int(parts[2]) if len(parts) == 3 else None
    if year is not None:
        return date(year, month, day)
    if anchor is None:
        raise ValueError("A statement closing date is needed to resolve transaction years.")
    candidates = []
    for year in [anchor.year - 1, anchor.year, anchor.year + 1]:
        try:
            candidates.append(date(year, month, day))
        except ValueError:
            pass
    return min(candidates, key=lambda candidate: abs((anchor - candidate).days))


def redact_account_numbers(text):
    return re.sub(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)", "[account redacted]", text)


def extract_statement_period(text, closing_hint=None):
    """Prefer labeled statement metadata over unrelated ranges in notices."""
    # Do not mistake the opening date in Chase's paired label for a closing date.
    header = re.sub(r"opening\s*/\s*closing\s+date", "Statement Period", text[:16000], flags=re.I)
    label = r"(?:statement\s+period|billing\s+(?:cycle|period)|statement\s+cycle)"
    labeled = list(re.finditer(rf"{label}\s*:?\s*{PERIOD}", header, re.I))
    closing = None
    for match in re.finditer(rf"\b(?:statement\s+closing\s+date|closing\s+date|statement\s+date)\s*:?\s*({FULL_DATE})\b", header, re.I):
        try:
            closing = parse_date(match[1])
            break
        except ValueError:
            continue
    periods = []
    for match in labeled or re.finditer(PERIOD, header, re.I):
        try:
            end = parse_date(match["end"])
            start = parse_date(match["start"], end)
        except ValueError:
            continue
        if 0 < (end - start).days <= 62:
            periods.append((start, end))
    if periods:
        matching = next((period for period in periods if period[1] == closing), None)
        start, period_end = matching or periods[0]
        # Explicit date and labeled range disagree: require review rather than
        # silently substituting a due date or a promotional window.
        if closing and closing != period_end:
            return closing - timedelta(days=30), closing, "statement", ["The closing date and date range differ. Review the statement period carefully."]
        return start, closing or period_end, "statement", []
    if closing:
        return closing - timedelta(days=30), closing, "statement", ["The statement start date was estimated. Correct it before saving."]
    if closing_hint:
        return closing_hint - timedelta(days=30), closing_hint, "manual", ["A manual closing-date fallback was used and the start date was estimated. Check both dates against the PDF."]
    raise StatementParseError("The statement closing date could not be read. Open the optional date fallback and retry this single PDF with its closing date.")


def parse_statement(pages, issuer, closing_hint=None):
    text = "\n".join(pages)
    if issuer not in ISSUERS or not re.search(ISSUERS[issuer], text, re.I):
        raise StatementParseError("The statement bank does not match the selected card. Choose the correct card.")
    if len(text.strip()) < 20:
        raise StatementParseError("This PDF has no usable text. Upload a bank-downloaded PDF; scanned statements need OCR and are not supported yet.")
    start, end, closing_source, warnings = extract_statement_period(text, closing_hint)
    due = re.search(rf"(?:payment\s+due\s+date|payment\s+due)\s*:?\s*({DATE})", text, re.I)
    due_date = parse_date(due[1], end + timedelta(days=25)) if due else None
    balances = {}
    for key, label in [("opening_balance", r"previous\s+balance"), ("closing_balance", r"new\s+balance(?:\s+total)?")]:
        match = re.search(rf"{label}\s*[:=]?\s*({MONEY})", text, re.I)
        balances[key] = str(money(match[1])) if match else None

    rows = []
    skipped = 0
    section = "purchase"
    pending = None
    # Chase prints rewards redemptions and interest-rate tables after Account
    # Activity. Those rows must not become additional account transactions.
    chase_activity = issuer == "chase" and bool(re.search(r"\bACCOUNT\s+ACTIVITY\b", text, re.I))
    inside_activity = not chase_activity
    capital_one_table = issuer == "capital_one" and bool(re.search(r"Trans\s+Date\s+Post\s+Date\s+Description", text, re.I))

    def flush():
        nonlocal pending, skipped
        if not pending:
            return
        amount_match = ROW_AMOUNT.match(pending["body"])
        if not amount_match:
            skipped += 1
            pending = None
            return
        try:
            transaction_date = parse_date(pending["date"], end)
            posted_date = parse_date(pending["posted"], end) if pending["posted"] else None
        except ValueError:
            skipped += 1
            pending = None
            return
        description = amount_match["description"].strip()
        if issuer == "bofa":
            # BofA appends a long reference number immediately before the amount.
            description = re.sub(r"\s+\d{12,25}(?:\s+\d{4})?$", "", description)
        description = redact_account_numbers(description)[:300]
        amount = money(amount_match["amount"])
        # The printed sign is authoritative. Merchant text must never turn a
        # phone bill or autopay purchase into a negative card payment.
        kind = pending["section"] if pending["section"] in {"fee", "interest"} else "purchase"
        if amount < 0:
            kind = "payment" if BANK_PAYMENT.search(description) else "credit"
        elif re.search(r"\b(?:annual(?:\s+membership)?|membership|yearly|late|foreign transaction)\s+fee\b", description, re.I):
            kind = "fee"
        elif re.search(r"\binterest\s+(?:charge|charged)\b", description, re.I):
            kind = "interest"
        if issuer == "bofa" and kind == "interest" and amount == 0:
            pending = None
            return  # Informational zero-interest lines are not account activity.
        if not description:
            skipped += 1
        else:
            rows.append({
                "transaction_date": transaction_date.isoformat(),
                "posted_date": posted_date.isoformat() if posted_date else "",
                "description": description,
                "amount": str(amount), "kind": kind, "source_page": pending["page"],
            })
        pending = None

    split_pages = [page.splitlines() for page in pages]
    for page_number, page_lines in enumerate(split_pages, 1):
        for line_index, raw_line in enumerate(page_lines):
            if issuer == "bofa" and re.match(r"^\s*\d{1,2}/\d{1,2}\s", raw_line):
                # This layout has separate four-digit reference/account columns.
                # Remove those columns before collapsing whitespace, retaining
                # merchant store numbers and payment funding-account text.
                raw_line = re.sub(
                    rf"\s{{2,}}\d{{4}}\s{{2,}}\d{{4}}(?=\s{{2,}}{MONEY}\s*$)",
                    "", raw_line,
                )
            line = " ".join(raw_line.split())
            if not line:
                continue
            # Section headings without dollar totals, not summary lines.
            upper = line.upper()
            if chase_activity:
                if re.fullmatch(r"ACCOUNT\s+ACTIVITY(?:\s*\(?CONTINUED\)?)?", upper):
                    flush()
                    inside_activity = True
                    continue
                if re.match(r"^(?:(?:\d{4}\s+)?TOTALS? YEAR.TO.DATE|INTEREST CHARGES|SHOP WITH POINTS ACTIVITY|REWARDS ACTIVITY|IMPORTANT (?:NEWS|MESSAGES))\b", upper):
                    flush()
                    inside_activity = False
                    continue
                if not inside_activity:
                    continue
                if re.search(r"STATEMENT DATE\s*:", upper) or re.match(r"^X?\s*0{4,}\d*\s+FIS\d+", upper):
                    flush()
                    continue
            heading = None
            if not re.search(r"\d\.\d{2}", line):
                if re.match(r"^(?:PAYMENTS?(?:,| AND| &|$)|OTHER CREDITS|CREDITS\b)", upper):
                    heading = "credit"
                elif re.match(r"^(?:PURCHASES|TRANSACTIONS|PURCHASE|SALES)\b", upper):
                    heading = "purchase"
                elif re.match(r"^FEES(?:\s+CHARGED)?$", upper):
                    heading = "fee"
                elif re.match(r"^INTEREST CHARGED$", upper):
                    heading = "interest"
            if heading:
                flush()
                section = heading
                continue
            # Avoid treating date ranges in statement headers as transactions.
            if re.search(rf"{DATE}\s*[-–—]\s*{DATE}", line, re.I):
                continue
            match = ROW_START.match(line)
            if issuer == "chase" and match and match["body"].upper() in {"WON", "YEN", "NEW TAIWAN DOLLAR"}:
                # Currency/date notes follow the already printed USD amount.
                # Require an exchange-rate line so a wrapped merchant named
                # WON, for example, still retains its actual dollar amount.
                following_lines = page_lines[line_index + 1:line_index + 17]
                if len(following_lines) < 16 and page_number < len(split_pages):
                    following_lines += split_pages[page_number][:16 - len(following_lines)]
                is_currency_note = False
                for following in following_lines:
                    following = " ".join(following.split())
                    if re.fullmatch(r"[\d,]+(?:\.\d+)? X \d+\.\d+ \(EXCHG RATE\)", following, re.I):
                        is_currency_note = True
                        break
                    if ROW_START.match(following) or re.fullmatch(MONEY, following, re.I):
                        break
                if is_currency_note:
                    flush()
                    continue
            if match and capital_one_table and not match["posted"]:
                # Capital One's activity table always prints both dates. The
                # two-column account summary can put the due date next to a
                # dollar amount; that is metadata, never a transaction.
                continue
            if match:
                flush()
                pending = {**match.groupdict(), "page": page_number, "section": section}
                if ROW_AMOUNT.match(pending["body"]):
                    flush()
            elif pending:
                # Support a transaction amount wrapped onto the next line.
                if len(pending["body"]) + len(line) < 500 and not re.match(r"^(?:TOTAL|PAGE|ACCOUNT|TRANS(?:ACTION)? DATE)", upper):
                    pending["body"] += " " + line
                    if ROW_AMOUNT.match(pending["body"]):
                        flush()
                else:
                    flush()
        flush()
    if not rows:
        raise StatementParseError("No transactions were recognized. This statement layout may not be supported yet; nothing was saved.")
    if len(rows) > MAX_ROWS:
        raise StatementParseError(f"This statement contains more than {MAX_ROWS} transactions. Split it into smaller statements.")
    if skipped:
        warnings.append(f"{skipped} date-like row(s) could not be read. Compare the preview with your PDF for missing transactions.")
    if any(not start - timedelta(days=7) <= date.fromisoformat(row["transaction_date"]) <= end for row in rows):
        warnings.append("Some transaction dates fall outside the statement period. Check dates and inferred years.")
    return {
        "period_start": start.isoformat(), "period_end": end.isoformat(),
        "due_date": due_date.isoformat() if due_date else "", **balances,
        "closing_date_source": closing_source,
        "rows": rows, "warnings": warnings, "parser_version": PARSER_VERSION,
        "card_identity": extract_card_identity(text),
    }
